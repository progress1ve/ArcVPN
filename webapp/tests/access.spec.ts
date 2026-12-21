import { test, expect, button, sbpOption, snap, tab, telegram } from './fixture'

test('Окончание пробного дня в открытом кабинете перепроверяется на сервере', async ({ page, data }) => {
  const [key] = data.status.keys
  await page.clock.install({ time: new Date('2026-03-16T13:00:00Z') })
  key.expires_at_unix = Date.parse('2026-03-16T13:05:00Z') / 1000
  key.is_trial = true
  await page.goto('/app')
  await tab(page, 'Профиль').click()
  await expect(page.locator('.arc-profile')).toBeVisible()
  key.is_active = false
  await page.clock.fastForward(302000)
  await expect(page.locator('.access-intro')).toBeVisible()
  await expect(page.locator('.arc-profile, .arc-nav')).toHaveCount(0)
  await page.getByRole('button', { name: /Выбрать тариф/ }).click()
  await expect(page.locator('.purchase-confirm')).toBeVisible()
})

test('Без доступа Mini App показывает только покупку, после подтверждения возвращается кабинет', async ({
  page,
  data,
}) => {
  const [active] = data.status.keys
  data.status.keys = []
  await telegram(page)
  await page.goto('/app')
  const buy = page.getByRole('button', { name: /Выбрать тариф от/ })
  await expect(buy).toBeVisible()
  await expect(page.locator('.page-access')).toHaveAttribute('data-arrival', 'launch')
  await expect(page.locator('.arc-nav, .arc-home, .home-stats, .logout, [role=alert]')).toHaveCount(0)
  expect(
    data.calls.filter((c) => ['/api/devices', '/api/referral', '/api/billing/recurring'].includes(c.path)),
  ).toHaveLength(0)
  for (const [width, height] of [
    [320, 640],
    [390, 844],
    [768, 1024],
    [1280, 900],
    [1600, 1000],
  ]) {
    await page.setViewportSize({ width, height })
    await snap(page, 'access')
    await expect(buy).toBeInViewport({ ratio: 0.99 })
    const benefits = (await page.locator('.access-benefits').boundingBox())!
    expect(benefits.y + benefits.height).toBeLessThanOrEqual((await buy.boundingBox())!.y)
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await buy.click()
  await expect(page.locator('.purchase-confirm')).toBeVisible()
  await expect(page.locator('.purchase-confirm')).toContainText('93')
  await expect(page.locator('.arc-plan[aria-pressed=true]')).toContainText('1 месяц')
  await page.setViewportSize({ width: 320, height: 640 })
  await expect(page.locator('.purchase-confirm')).toBeInViewport({ ratio: 0.99 })
  await snap(page, 'access-catalog')
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByText('Докупить трафик или устройства')).toHaveCount(0)
  await snap(page, 'access-catalog')
  await button(page, 'Создать свой тариф').click()
  await expect(page.locator('.builder')).toBeVisible()
  await page.evaluate('pressBack()')
  await expect(page.locator('.builder')).toHaveCount(0)
  await page.evaluate('pressBack()')
  await buy.click()
  await page.locator('.purchase-confirm').click()
  await sbpOption(page).click()
  await page.locator('.pay-now').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  await button(page, 'Закрыть окно').click()
  await expect(page.locator('.arc-nav')).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Ожидаем оплату')
  data.payment = 'succeeded'
  data.applied = true
  data.status.keys = [active]
  await button(page, 'Я оплатил, проверить').click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Оплата прошла')
  await button(page, 'Вернуться в кабинет').click()
  await expect(tab(page, 'Главная')).toBeVisible()
  await expect(button(page, 'Подключить VPN')).toBeVisible()
  expect(data.calls.filter((c) => c.method === 'POST' && c.path.startsWith('/api/payments/'))).toHaveLength(1)
})

test('Бесплатный день можно повторить после ошибки, предложение доступно и после его окончания', async ({
  page,
  data,
}) => {
  data.status.keys = []
  data.devices.devices = []
  Object.assign(data.account, {
    identity_source: 'email',
    email_verified: true,
    free_trial_available: true,
    paid_trial_offer: 'available',
    trial_offer: { paid_amount_rub: 10, paid_days: 7, renewal_amount_rub: 145, renewal_period_days: 30 },
  })
  await page.route('**/api/trials/email-free', (route) => route.fulfill({ status: 503, json: { ok: false } }))
  await page.goto('/app')
  await expect(page.getByText('Не удалось активировать бесплатный день')).toBeVisible()
  await expect(page.locator('.arc-nav, .access-cta')).toHaveCount(0)
  await page.unroute('**/api/trials/email-free')
  await button(page, 'Повторить').click()
  await expect(tab(page, 'Профиль')).toBeVisible()
  await expect(page.locator('.trial-extension')).toBeVisible()
  data.status.keys[0].is_active = false
  data.status.keys[0].expires_at_unix = Math.floor(Date.now() / 1000) - 86400
  await page.reload()
  await expect(page.locator('.access-cta')).toContainText('7 дней за 10')
  await expect(page.locator('.access-cta')).toContainText('145')
  await expect(page.locator('.arc-nav')).toHaveCount(0)
  await snap(page, 'trial-expired')
  await page.getByRole('button', { name: /7 дней за 10/ }).click()
  await sbpOption(page).click()
  await expect(page.locator('.pay-now')).toBeDisabled()
  await button(page, 'Закрыть').click()
  await button(page, 'Все тарифы').click()
  await expect(page.locator('.purchase-confirm')).toBeVisible()
  expect(data.free).toEqual(1)
  expect(data.calls.filter((c) => c.method === 'POST' && c.path.startsWith('/api/payments/'))).toHaveLength(0)
})

test('Цена персонального предложения сохраняется при переходе к выбору тарифа', async ({ page, data }) => {
  data.status.keys = []
  Object.assign(data.account, {
    first_purchase_discount_offer: {
      active: true,
      has_discount: true,
      early_schedule: true,
      offer_code: 'first_purchase_discount_15',
      discount_percent: 15,
      prices_cents: { 1: 7905 },
    },
  })
  await page.goto('/app')
  await page.getByRole('button', { name: /Выбрать тариф от 79,05/ }).click()
  await expect(page.locator('.purchase-confirm')).toContainText('79,05')
})

test('Если в Telegram нет учётной записи, объясняем как продолжить и проверяем повторно', async ({
  page,
  data,
}) => {
  await telegram(page)
  data.status.keys = []
  await page.route('**/api/account', (route) =>
    route.fulfill({ status: 404, json: { error: 'user_not_found' } }),
  )
  await page.goto('/app')
  await expect(page.getByRole('alert')).toContainText('Старт')
  await expect(page.locator('.arc-nav')).toHaveCount(0)
  await page.unroute('**/api/account')
  await button(page, 'Повторить').click()
  await expect(page.getByRole('button', { name: /Выбрать тариф от/ })).toBeVisible()
})

test('Прямые ссылки без подписки ведут к выбору тарифа, конструктор доступен', async ({ page, data }) => {
  data.status.keys = []
  for (const screen of ['devices', 'connect', 'billing', 'addons', 'email']) {
    await page.goto('/app/?screen=' + screen)
    await expect(page.locator('.access-intro')).toBeVisible()
    await expect(page.locator('.arc-nav, .inner, .arc-home, .arc-connect')).toHaveCount(0)
  }
  await page.goto('/app?screen=custom-tariff')
  await expect(page.locator('.builder')).toBeVisible()
  await button(page, 'Назад').click()
  await button(page, 'Назад').click()
  await expect(page.locator('.access-intro')).toBeVisible()
})

test('Ошибка статуса не предлагает оплату, а ошибка устройств не закрывает доступ', async ({ page }) => {
  await page.route('**/api/status', (route) => route.fulfill({ json: { ok: true } }))
  await page.goto('/app')
  await expect(page.getByRole('alert')).toContainText('Кабинет временно недоступен')
  await expect(page.locator('.access-cta')).toHaveCount(0)
  await page.unroute('**/api/status')
  await page.route('**/api/devices', (route) => route.fulfill({ status: 503, json: { ok: false } }))
  await button(page, 'Повторить').click()
  await expect(tab(page, 'Главная')).toBeVisible()
  await expect(page.locator('.access-cta')).toHaveCount(0)
})

test('Платёж уже принят, но статус ещё не обновился — повторная покупка недоступна', async ({
  page,
  data,
}) => {
  const [active] = data.status.keys
  data.status.keys = []
  data.payment = 'succeeded'
  data.applied = true
  await page.goto('/app?payment=sample')
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Оплата прошла')
  await expect(button(page, 'Подключить VPN')).toHaveCount(0)
  await button(page, 'Закрыть окно').click()
  await expect(page.getByText('Подключаем подписку')).toBeVisible()
  await expect(page.locator('.access-cta, .arc-nav')).toHaveCount(0)
  data.status.keys = [active]
  await button(page, 'Обновить статус').click()
  await expect(tab(page, 'Главная')).toBeVisible()
})
