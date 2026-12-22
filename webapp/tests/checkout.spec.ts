import { test, expect, button, sbpOption, tab, snap, telegram } from './fixture'

test('Для старого заказа используется только актуальная ссылка банка из API', async ({ page, data }) => {
  await telegram(page)
  await page.goto('/app')
  await page.evaluate(() =>
    localStorage.setItem(
      'arcvpn-pending-payment',
      JSON.stringify({
        orderId: 'local',
        kind: 'subscription',
        confirmationUrl: 'https://example.test/obsolete',
        savedAt: Date.now(),
      }),
    ),
  )
  await page.reload()
  await button(page, 'Открыть оплату снова').click()
  expect(await page.evaluate('tgCalls.includes("https://example.test/verified")')).toBeTruthy()
  expect(await page.evaluate('tgCalls.includes("https://example.test/obsolete")')).toBeFalsy()
  data.payment = 'succeeded'
  await button(page, 'Я оплатил, проверить').click()
  await expect(page.getByText(/Банк обрабатывает платёж/)).toBeVisible()
  await expect(button(page, 'Открыть оплату снова')).toHaveCount(0)
  expect(data.calls.filter((c) => c.method === 'POST')).toHaveLength(0)
})

test('Недоступная оплата не создаёт заказ и не показывает платное предложение', async ({ page, data }) => {
  data.catalog.payment_methods = { card: false, sbp: false }
  Object.assign(data.account, {
    identity_source: 'email',
    paid_trial_offer: 'available',
    trial_offer: { paid_amount_rub: 10, paid_days: 7, renewal_amount_rub: 145, renewal_period_days: 30 },
  })
  await page.goto('/app')
  await button(page, 'Продлить подписку').click()
  await page.locator('.purchase-confirm').click()
  await expect(page.getByRole('alert')).toContainText('Оплата сейчас недоступна')
  await expect(page.locator('.pay-now')).toHaveCount(0)
  await expect(page.getByRole('switch')).toHaveCount(0)
  expect(data.calls.filter((c) => c.path.startsWith('/api/payments/'))).toHaveLength(0)
})

test('СБП, промокод, недоступное автопродление и возврат из банка', async ({ page, data }) => {
  data.account.trial_methods = { sbp: false, bank_card: true }
  await page.goto('/app?screen=tariffs&product=standard&months=3')
  await page.locator('.purchase-confirm').click()
  await sbpOption(page).click()
  await expect(page.getByRole('switch')).toHaveCount(0)
  await expect(page.getByRole('dialog')).not.toContainText('Банковская карта')
  await page.getByPlaceholder('Промокод').fill('bad')
  await button(page, 'Применить').click()
  await expect(page.getByText('Промокод не найден.')).toBeVisible()
  await expect(page.locator('.pay-now')).toBeDisabled()
  await page.getByPlaceholder('Промокод').fill('START10')
  await button(page, 'Применить').click()
  await expect(page.locator('.pay-now')).toContainText('360')
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find((c) => c.path.endsWith('/sbp'))?.data).toMatchObject({
    tariff_id: 6,
    devices: 3,
    lte_gb: 45,
    promocode: 'START10',
    auto_renew: false,
    custom: false,
    expected_amount_cents: 36000,
  })
  await page.reload()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  await button(page, 'Вернуться в кабинет').click()
  await button(page, 'Проверить оплату').click()
  data.payment = 'succeeded'
  await page.goto('/app/?payment=sample')
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  data.applied = true
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Оплата прошла')
  expect(await page.evaluate(() => localStorage.getItem('arcvpn-pending-payment'))).toBeNull()
  expect(page.url()).not.toContain('payment=')
  expect(data.calls.filter((c) => c.path.startsWith('/api/payments/') && c.method === 'POST')).toHaveLength(1)
  await page.getByRole('dialog').getByRole('button', { name: 'Подключить VPN' }).click()
  await expect(page.locator('.arc-connect')).toBeVisible()
})

test('Конструктор лендинга сохраняет выбранные параметры при переходе в кабинет', async ({ page }) => {
  await page.goto('/')
  const builder = page.locator('details.custom-plan')
  await builder.locator('summary').click()
  await builder.getByRole('button', { name: '6 мес.' }).click()
  const range = builder.getByRole('slider')
  await range.press('End')
  await expect(builder.getByRole('button', { name: 'На одно устройство больше' })).toBeDisabled()
  await range.press('ArrowLeft')
  const delayed = page.waitForRequest((req) => req.url().includes('lte_quota_gb=175'))
  await builder.getByRole('button', { name: '175 ГБ', exact: true }).click()
  await delayed
  await builder.getByRole('button', { name: '225 ГБ', exact: true }).click()
  await expect(builder.locator('.quote')).toContainText('850')
  const proceed = builder.getByRole('link', { name: 'Создать тариф' })
  await expect(proceed).toHaveAttribute('href', '/app?screen=custom-tariff&months=6&devices=14&lte=225')
  await proceed.click()
  await expect(page.locator('.arc-stepper')).toContainText('14')
  await expect(button(page, '6 мес.')).toHaveAttribute('aria-pressed', 'true')
  await expect(button(page, '225 ГБ')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.price-summary')).toContainText('850')
})

test('Конструктор, выбор 1–15 устройств и устаревшие ответы котировки', async ({ page, data }) => {
  await page.goto('/app?screen=custom-tariff&months=6')
  await expect(button(page, '6 мес.')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.arc-chips:not(.terms) button')).toHaveCount(9)
  await button(page, '175 ГБ').click()
  await page.waitForRequest((r) => r.url().includes('lte_quota_gb=175'))
  await button(page, '225 ГБ').click()
  await expect(page.locator('.price-summary')).toContainText('850')
  await page.waitForTimeout(720)
  await expect(page.locator('.price-summary')).toContainText('850')
  await button(page, 'Уменьшить количество устройств').click()
  await button(page, 'Уменьшить количество устройств').click()
  await expect(button(page, 'Уменьшить количество устройств')).toBeDisabled()
  for (let i = 1; i < 15; i++) await button(page, 'Увеличить количество устройств').click()
  await expect(button(page, 'Увеличить количество устройств')).toBeDisabled()
  await button(page, '500 ГБ').click()
  await expect(page.locator('.price-summary')).toContainText(/1\s737/)
  await page.locator('.purchase-confirm').click()
  await sbpOption(page).click()
  await page.getByRole('switch').click()
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find((c) => c.path === '/api/payments/sbp')?.data).toMatchObject({
    tariff_id: 7,
    custom: true,
    devices: 15,
    lte_gb: 500,
    expected_amount_cents: 173700,
    auto_renew: true,
  })
  data.payment = 'review'
  await page.reload()
  await expect(page.getByText('Платёж на проверке')).toBeVisible()
  await button(page, 'Написать в поддержку').click()
  await expect(page.locator('.arc-chat')).toBeVisible()
})

test('Докупка, отдельные цены и отмена без рекуррента', async ({ page, data }) => {
  data.catalog.addons.device_price_rub = 27
  data.catalog.addons.lte_prices_rub[15] = 32
  await page.goto('/app/?screen=addons&addon=devices')
  await page.getByRole('button', { name: /15 ГБ 32/ }).click()
  await expect(page.locator('.purchase-confirm')).toContainText('59')
  await page.locator('.purchase-confirm').click()
  await expect(page.getByRole('switch')).toHaveCount(0)
  await expect(page.getByPlaceholder('Промокод')).toHaveCount(0)
  await sbpOption(page).click()
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find((c) => c.path.endsWith('/sbp'))?.data).toEqual({
    addon: { devices: 1, lte_gb: 15 },
    expected_amount_cents: 5900,
  })
  data.payment = 'canceled'
  await page.goto('/app/?payment=sample&screen=addons')
  await expect(page.getByText('Платёж отменён')).toBeVisible()
  await button(page, 'Попробовать снова').click()
  await expect(page.locator('.purchase-confirm')).toContainText('59')
})

test('Оплата пробного периода только по согласию и после бесплатного дня', async ({ page, data }) => {
  data.unauthorized = true
  data.status.keys = []
  await page.goto('/app')
  await expect(button(page, 'Войти через Telegram')).toBeEnabled()
  await snap(page, 'login')
  await page.getByLabel('Email', { exact: true }).fill('alexey@example.test')
  await button(page, 'Продолжить по email').click()
  await expect(page.getByLabel('Код из письма')).toBeVisible()
  await page.reload()
  await page.getByLabel('Код из письма').fill('123456')
  await button(page, 'Подтвердить').click()
  await expect(page.getByText('Бесплатный день активирован')).toBeVisible()
  expect(data.free).toEqual(1)
  await expect(tab(page, 'Главная')).toBeVisible()
  await expect(page.locator('.trial-extension')).toContainText('Ещё 7 дней за 10')
  await expect(page.locator('.trial-extension')).toContainText('145')
  await expect(page.locator('.trial-extension')).toContainText('30 дней')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByText('Бесплатный день активирован')).toBeHidden()
  await snap(page, 'free-day')
  await page.locator('.offer').click()
  await expect(page.getByText(/Стандарт · 7 дней/)).toBeVisible()
  await snap(page, 'week')
  await sbpOption(page).click()
  await snap(page, 'week-confirm')
  await expect(page.locator('.pay-now')).toBeDisabled()
  await page.getByRole('switch').click()
  await button(page, 'К способу оплаты').click()
  await sbpOption(page).click()
  await expect(page.locator('.pay-now')).toBeDisabled()
  await page.getByRole('switch').click()
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find((c) => c.path.endsWith('/email-trial'))?.data).toEqual({
    method: 'sbp',
    renewal_amount_rub: 145,
  })
  expect(data.calls.filter((c) => c.path.endsWith('/email/request'))).toHaveLength(1)
})

test('Вход из бота, серверная скидка, предложение без скидки и обычный тариф', async ({ page, data }) => {
  data.account.trial_pre_expiry_offer = {
    eligible: true,
    tariff_id: 5,
    offer_code: 'trial_pre_expiry_std_1m',
    vpn_key_id: 3,
  }
  data.account.first_purchase_discount_offer = {
    active: true,
    has_discount: true,
    offer_code: 'first_purchase_discount_10',
    tariff_id: 5,
    vpn_key_id: 3,
    discount_percent: 10,
    final_amount_cents: 13050,
    prices_cents: { 5: 13050 },
  }
  await page.goto('/app?screen=tariffs&offer_entry=first_purchase_discount_10')
  await expect(page.locator('.purchase-confirm')).toContainText('130,50')
  await expect
    .poll(() => data.calls.find((c) => c.path.endsWith('trial-pre-expiry/event'))?.data)
    .toMatchObject({ event: 'clicked', surface: 'telegram' })
  await page.locator('.purchase-confirm').click()
  await sbpOption(page).click()
  await page.locator('.pay-now').click()
  await expect(page.getByText('Ожидаем оплату')).toBeVisible()
  expect(data.calls.find((c) => c.path.endsWith('/payments/sbp'))?.data).toMatchObject({
    tariff_id: 5,
    discount_offer_amount_cents: 13050,
    discount_offer_percent: 10,
    discount_offer_tariff_id: 5,
    discount_offer_vpn_key_id: 3,
    offer_code: 'trial_pre_expiry_std_1m',
    offer_vpn_key_id: 3,
  })
  await page.evaluate(() => localStorage.clear())
  data.account.first_purchase_discount_offer = null
  await page.goto('/app?screen=tariffs&offer_entry=first_purchase_discount_20')
  await expect(page.getByText('Предложение недоступно')).toBeVisible()
  await button(page, 'Открыть все тарифы').click()
  await expect(page.locator('.purchase-confirm')).toBeVisible()
  await page.goto('/app?offer_entry=trial_pre_expiry_tg')
  await expect(page.locator('.purchase-confirm')).toContainText('145')
  await page.goto('/app/?screen=tariffs&product=family&months=12')
  await expect(button(page, 'Семейный')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.arc-plan[aria-pressed=true]')).toContainText('12 месяцев')
})

test('Ранняя скидка на свой тариф и промокод возврата только для своего сценария', async ({ page, data }) => {
  data.account.first_purchase_discount_offer = {
    active: true,
    has_discount: true,
    early_schedule: true,
    offer_code: 'first_purchase_discount_15',
    discount_percent: 15,
    prices_cents: { 6: 33915 },
  }
  await page.goto('/app/?offer_entry=first_purchase_discount_15')
  await expect(page.locator('.purchase-confirm')).toContainText('339,15')
  await button(page, 'Создать свой тариф').click()
  await expect(page.locator('.price-summary')).toContainText('339,15')
  expect(data.calls.some((c) => c.path === '/api/tariffs/custom-quote')).toBeTruthy()
  await page.locator('.purchase-confirm').click()
  await expect(page.getByText('Учтена скидка 15% на первую покупку')).toBeVisible()
  await button(page, 'Закрыть').click()
  data.account.first_purchase_discount_offer = null
  await page.goto('/app/?screen=tariffs&offer=trial_winback')
  await expect(page.locator('.purchase-confirm')).toContainText('320')
  await expect(page.locator('.arc-plan[aria-pressed=true]')).toContainText('−20%')
  await page.locator('.purchase-confirm').click()
  await sbpOption(page).click()
  await expect(page.locator('.pay-now')).toContainText('320')
  await expect(page.getByRole('switch')).toHaveCount(0)
  await page.locator('.pay-now').click()
  await expect(page.getByText('Ожидаем оплату')).toBeVisible()
  expect(data.calls.find((c) => c.path.endsWith('/payments/sbp'))?.data).toMatchObject({
    promocode: 'ARCTRIAL20',
    auto_renew: false,
  })
})

test('Обновлённая цена требует нового подтверждения, даже когда доступна только СБП', async ({
  page,
  data,
}) => {
  data.catalog.payment_methods = { card: false, sbp: true }
  await page.goto('/app/?screen=tariffs')
  await page.locator('.purchase-confirm').click()
  await expect(page.locator('.method-option')).toHaveCount(1)
  await expect(page.locator('.method-option')).toContainText('СБП')
  await sbpOption(page).click()
  data.priceChanged = true
  data.catalog.tariffs[5].price_rub = 415
  await page.locator('.pay-now').click()
  await expect(page.getByText(/Стоимость изменилась/)).toBeVisible()
  expect(data.calls.filter((c) => c.path.endsWith('/payments/sbp'))).toHaveLength(1)
  await page.locator('.pay-now').click()
  await expect(page.locator('.pay-now')).toContainText('415')
  expect(data.calls.filter((c) => c.path.endsWith('/payments/sbp'))).toHaveLength(1)
})

test('Прямая ссылка, импорт Happ, восстановление старого заказа и TTL', async ({ page }) => {
  await telegram(page)
  await page.goto('/app/#connect')
  await page.getByRole('button', { name: /Linux/ }).click()
  await button(page, 'К импорту подписки').click()
  await button(page, 'Импортировать в Happ').click()
  expect(await page.evaluate('tgCalls.includes("https://example.test/import")')).toBeTruthy()
  await page.evaluate(() =>
    localStorage.setItem(
      'arcvpn-pending-payment',
      JSON.stringify({ orderId: 'local', kind: 'subscription', savedAt: Date.now() }),
    ),
  )
  await page.goto('/app')
  await expect(page.getByText('Ожидаем оплату')).toBeVisible()
  await page.evaluate(() =>
    localStorage.setItem(
      'arcvpn-pending-payment',
      JSON.stringify({ orderId: 'local', savedAt: Date.now() - 50 * 3600000 }),
    ),
  )
  await page.reload()
  await expect(tab(page, 'Главная')).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('Оба стикера оплаты продолжают двигаться после первого цикла', async ({ page, data }) => {
  await page.goto('/app?screen=tariffs')
  await page.locator('.purchase-confirm').click()
  for (const stage of ['summary', 'confirmation']) {
    if (stage === 'confirmation') await sbpOption(page).click()
    const sticker = page.locator('.payment-emblem .payment-sticker svg')
    await expect(sticker).toBeVisible()
    await page.waitForTimeout(3250)
    if (stage === 'summary') {
      const mark = page.locator('.sbp-mark svg')
      const initial = await mark.innerHTML()
      await expect.poll(() => mark.innerHTML(), { timeout: 2400 }).not.toBe(initial)
    }
    const frame = await sticker.innerHTML()
    await expect.poll(() => sticker.innerHTML(), { timeout: 2400 }).not.toBe(frame)
  }
  expect(data.calls.filter((c) => c.path.startsWith('/api/payments/'))).toHaveLength(0)
})

test('Стикеры следуют системной настройке движения и не инициируют платёж', async ({ page, data }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/app?screen=tariffs')
  await page.locator('.purchase-confirm').click()
  const sticker = page.locator('.payment-sticker')
  const still = page.locator('.payment-emblem > img')
  await expect(still).toBeVisible()
  await expect(sticker.locator('svg')).toHaveCount(0)
  await sbpOption(page).click()
  await expect(still).toBeVisible()
  await expect(sticker.locator('svg')).toHaveCount(0)
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await expect(sticker.locator('svg')).toBeVisible()
  const frame = await sticker.innerHTML()
  await expect.poll(() => sticker.innerHTML()).not.toBe(frame)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(sticker.locator('svg')).toHaveCount(0)
  await expect(still).toBeVisible()
  expect(data.calls.filter((c) => c.path.startsWith('/api/payments/'))).toHaveLength(0)
})

test('Оплата через Crypto и CryptoBot без автопродления и с проверкой статуса', async ({ page, data }) => {
  data.catalog.payment_methods = { sbp: true, card: true, crypto: true, cryptobot: true }
  await page.goto('/app?screen=tariffs&product=standard&months=3')
  await page.locator('.purchase-confirm').click()
  await expect(page.getByRole('button', { name: /Crypto\s+USDT и другие монеты/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /CryptoBot\s+Оплата криптовалютой/ })).toBeVisible()
  await page.getByRole('button', { name: /CryptoBot\s+Оплата криптовалютой/ }).click()
  await expect(page.getByRole('heading', { name: 'Оплата CryptoBot' })).toBeVisible()
  await expect(page.getByRole('switch')).toHaveCount(0)
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find((c) => c.path === '/api/payments/cryptobot' && c.method === 'POST')?.data).toMatchObject({
    tariff_id: 6,
    auto_renew: false,
    expected_amount_cents: 39900,
  })
  data.payment = 'succeeded'
  data.applied = true
  await button(page, 'Я оплатил, проверить').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Оплата прошла')
})


for (const renew of [false, true]) {
  test('Карта и отдельное согласие на продление · ' + renew, async ({ page, data }) => {
    data.allowCardCheckout = true
    await page.goto('/app?screen=tariffs&product=standard&months=3')
    await page.locator('.purchase-confirm').click()
    await sbpOption(page).click()
    await page.getByRole('switch').click()
    await button(page, 'К способу оплаты').click()
    await page.getByRole('button', { name: /Банковская карта/ }).click()
    const toggle = page.getByRole('switch')
    await expect(toggle).not.toBeChecked()
    if (renew) await toggle.click()
    await page.locator('.pay-now').click()
    await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
    const requests = data.calls.filter(c => c.method === 'POST' && c.path.startsWith('/api/payments/'))
    expect(requests).toHaveLength(1)
    expect(requests[0]).toMatchObject({
      path: '/api/payments/card', data: { auto_renew: renew, expected_amount_cents: 39900 },
    })
  })
}

test('Пробный период только по карте требует явного согласия', async ({ page, data }) => {
  data.status.keys = []
  data.catalog.payment_methods = { card: true, sbp: false }
  Object.assign(data.account, {
    identity_source: 'email', email_verified: true, free_trial_available: false,
    paid_trial_offer: 'available', trial_methods: { sbp: false, bank_card: true },
    trial_offer: { paid_amount_rub: 10, paid_days: 7, renewal_amount_rub: 145, renewal_period_days: 30 },
  })
  await page.goto('/app')
  await page.getByRole('button', { name: /7 дней за 10/ }).click()
  await page.getByRole('button', { name: /Банковская карта/ }).click()
  await expect(page.locator('.pay-now')).toBeDisabled()
  await page.getByRole('switch').click()
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find(c => c.path === '/api/payments/email-trial')?.data).toMatchObject({
    method: 'bank_card', renewal_amount_rub: 145,
  })
})


test('Докупка картой не предлагает автопродление', async ({ page, data }) => {
  data.allowCardCheckout = true
  await page.goto('/app/?screen=addons&addon=devices')
  await page.locator('.purchase-confirm').click()
  await page.getByRole('button', { name: /Банковская карта/ }).click()
  await expect(page.getByRole('switch')).toHaveCount(0)
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  expect(data.calls.find(c => c.path === '/api/payments/card')?.data).toEqual({
    addon: { devices: 1, lte_gb: 0 }, expected_amount_cents: 2500,
  })
})