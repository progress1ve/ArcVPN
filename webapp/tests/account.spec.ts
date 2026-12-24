import { test, expect, button, snap, tab, telegram } from './fixture'

test('Единая ссылка, переименование, освобождение и восстановление устройства', async ({ page, data }) => {
  await page.context().grantPermissions(['clipboard-write', 'clipboard-read'])
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/app?screen=devices')
  await button(page, 'Скопировать ссылку подписки').click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(data.status.keys[0].sub_url)
  await page.locator('summary').click()
  await expect(button(page, 'Восстановить')).toBeDisabled()
  await expect(page.getByText('Для восстановления нужно свободное место.')).toBeVisible()
  await button(page, 'Название').first().click()
  const name = page.getByLabel('Название устройства')
  await name.fill(' ')
  await expect(button(page, 'Сохранить')).toBeDisabled()
  await name.fill('Рабочий телефон')
  await button(page, 'Сохранить').click()
  await expect(page.getByText('Рабочий телефон')).toBeVisible()
  await snap(page, 'devices')
  const dialog = page.getByRole('dialog')
  await button(page, 'Освободить').first().click()
  await button(page, 'Отмена').click()
  expect(data.calls.filter((c) => c.method === 'DELETE')).toHaveLength(0)
  await button(page, 'Освободить').first().click()
  await dialog.getByRole('button', { name: 'Освободить' }).click()
  await expect(page.getByRole('heading', { name: 'Подключено 2 из 3' })).toBeVisible()
  await page.locator('details article').filter({ hasText: 'Рабочий телефон' }).getByRole('button').click()
  await dialog.getByRole('button', { name: 'Восстановить' }).click()
  await expect(page.getByRole('heading', { name: 'Подключено 3 из 3' })).toBeVisible()
  expect(data.devices.devices.find((d) => d.id === 1)?.display_name).toBe('Рабочий телефон')
  expect(data.calls.filter((c) => c.path.endsWith('/restore'))).toHaveLength(1)
})

test('Отключение продления, подтверждение email, отвязка и выход из браузера', async ({ page, data }) => {
  await page.goto('/app?screen=billing')
  await expect(page.getByText('Карта Мир')).toBeVisible()
  await snap(page, 'billing')
  await button(page, 'Отключить и отвязать способ оплаты').click()
  await page.keyboard.press('Escape')
  expect(data.billing).toBe(true)
  await button(page, 'Отключить и отвязать способ оплаты').click()
  await button(page, 'Подтвердить отключение').click()
  await expect(page.getByText('Автопродление выключено')).toBeVisible()
  expect(data.billing).toBe(false)
  await button(page, 'Назад').click()
  await page.getByRole('button', { name: /Email Привязать/ }).click()
  await page.getByPlaceholder('name@example.com').fill('reader@example.test')
  await button(page, 'Получить код').click()
  await page.getByLabel('Код из письма').fill('123456')
  await button(page, 'Подтвердить').click()
  await expect(page.getByText('Подтверждённый email')).toBeVisible()
  expect(data.calls.filter((c) => c.path.endsWith('/verify')).at(-1)?.data.purpose).toEqual('link')
  await snap(page, 'email')
  await button(page, 'Отвязать email').click()
  await button(page, 'Отвязать').click()
  await expect(button(page, 'Получить код')).toBeVisible()
  await button(page, 'Назад').click()
  await button(page, 'Выйти из аккаунта').click()
  await button(page, 'Выйти').click()
  await expect(button(page, 'Продолжить по email')).toBeVisible()
  expect(data.unauthorized).toBe(true)
})

test('Профиль без Telegram, длинные значения и выход при просроченном доступе', async ({ page, data }) => {
  Object.assign(data.account, {
    telegram_id: 450000012345678,
    username: '',
    first_name: '',
    email_verified: true,
    email: 'alexandra.sergeevna.verylongname@example.test',
    identity_source: 'email',
  })
  data.status.telegram_id = data.account.telegram_id
  await page.setViewportSize({ width: 320, height: 650 })
  await page.goto('/app')
  await tab(page, 'Профиль').click()
  await expect(page.locator('.arc-profile')).not.toContainText('450000012345678')
  await snap(page, 'profile-long')
  await page.getByRole('button', { name: /Email alexandra/ }).click()
  await expect(button(page, 'Отвязать email')).toHaveCount(0)
  await expect(page.getByText(/единственный способ входа/)).toBeVisible()
  await snap(page, 'only-email')
  await page.setViewportSize({ width: 900, height: 700 })
  await button(page, 'Назад').click()
  await snap(page, 'profile-long')
  Object.assign(data.status.keys[0], {
    is_active: false,
    expires_at_unix: Math.floor(Date.now() / 1000) - 86400,
  })
  await page.setViewportSize({ width: 320, height: 650 })
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Продлите подписку' })).toBeVisible()
  await expect(page.locator('.arc-nav, .arc-home')).toHaveCount(0)
  await snap(page, 'expired')
  await button(page, 'Выйти из аккаунта').click()
  await button(page, 'Выйти').click()
  await expect(button(page, 'Продолжить по email')).toBeVisible()
})

test('Числовой флаг is_ai не попадает в чат, сообщение из одного нуля сохраняется', async ({
  page,
  data,
}) => {
  const created_at = new Date().toISOString()
  data.messages[0].is_ai = 1
  data.messages.push(
    { id: 2, sender: 'user', is_ai: 0, body: '0', created_at },
    { id: 3, sender: 'admin', is_ai: 0, body: 'Принято', created_at },
  )
  await page.goto('/app')
  await tab(page, 'Поддержка').click()
  await button(page, 'Перейти в чат').click()
  await expect(page.locator('.outgoing p')).toHaveText('0')
  await expect(page.locator('.chat-entry')).toHaveCount(3)
  expect(
    await page
      .locator('.chat-entry')
      .evaluateAll(
        (nodes) =>
          nodes.flatMap((entry) =>
            Array.from(entry.childNodes).filter(
              (node) => node.nodeType === Node.TEXT_NODE && node.textContent?.trim(),
            ),
          ).length,
      ),
  ).toBe(0)
  await expect(button(page, 'Позвать менеджера')).toHaveCount(1)
})

test('Длинный диалог прокручивается до ответа, кнопки и поле остаются на экране', async ({ page, data }) => {
  await page.setViewportSize({ width: 360, height: 800 })
  const created_at = new Date().toISOString()
  data.messages.length = 0
  for (let id = 1; id <= 24; id++) {
    const mine = id % 2 === 1
    data.messages.push({
      id,
      sender: mine ? 'user' : 'admin',
      is_ai: mine ? 0 : 1,
      body: mine
        ? 'Где можно посмотреть список устройств?'
        : 'На главной нажмите «Устройства». Там перечислены все устройства, подключённые к подписке.',
      created_at,
    })
  }
  await page.goto('/app')
  await tab(page, 'Поддержка').click()
  await button(page, 'Перейти в чат').click()
  const history = page.getByRole('log')
  await expect(history.locator('.chat-entry')).toHaveCount(24)
  await expect
    .poll(() =>
      history.evaluate((el) => el.scrollTop > 0 && el.scrollHeight - el.scrollTop - el.clientHeight < 2),
    )
    .toBe(true)
  await expect(button(page, 'Позвать менеджера')).toBeInViewport({ ratio: 0.99 })
  await history.evaluate((el) => el.scrollTo(0, 0))
  await expect(history.locator('.chat-entry').first()).toBeInViewport({ ratio: 0.99 })
  await expect(button(page, 'Выбрать тему')).toBeInViewport({ ratio: 0.99 })
  await expect(page.getByLabel('Сообщение', { exact: true })).toBeInViewport({ ratio: 0.99 })
})

test('В профиле Telegram фото даёт размытый фон, а почта занимает одну строку', async ({ page, data }) => {
  const photo = 'https://example.test/portrait'
  await telegram(page, photo)
  await page.route(photo, (route) =>
    route.fulfill({ path: process.env.ARC_QA_AVATAR || 'src/cabinet/assets/referral-gift-v2.webp' }),
  )
  const email = 'alexander_m17@example.org'
  Object.assign(data.account, { email, email_verified: true })
  const preload = page.waitForRequest(photo)
  await page.goto('/app')
  await preload
  await tab(page, 'Профиль').click()
  await expect(page.locator('.avatar')).toHaveCSS('box-shadow', 'none')
  await expect(page.locator('.avatar')).toHaveCSS('background-image', 'none')
  const avatar = page.locator('.avatar img')
  await expect(avatar).toHaveAttribute('src', photo)
  await avatar.evaluate((img: HTMLImageElement) => img.decode())
  const backdrop = page.locator('.avatar-backdrop img')
  await expect(backdrop).toHaveAttribute('src', photo)
  await backdrop.evaluate((img: HTMLImageElement) => img.decode())
  await expect(backdrop).toHaveCSS('filter', /blur\(/)
  await expect(avatar).toHaveCSS('filter', 'none')
  await expect(page.locator('.arc')).toHaveCSS('background-color', 'rgb(0, 0, 0)')
  for (const width of [320, 360, 448, 1280]) {
    await page.setViewportSize({ width, height: 900 })
    const address = page.locator('.account-email')
    await expect(address).toHaveText(email)
    expect(
      await address.evaluate((el) => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) + 1),
    ).toBeTruthy()
    if (width >= 448) expect(await address.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    await snap(page, 'avatar')
  }
  await page.getByRole('button', { name: /Email/ }).click()
  await expect(page.getByText(email, { exact: true })).toBeVisible()
})

test('Повторный вход в профиль использует загруженное фото до смены адреса Telegram', async ({ page }) => {
  const photo = 'https://example.test/portrait'
  const requests: string[] = []
  await telegram(page, photo)
  await page.route(photo + '*', (route) => {
    requests.push(route.request().url())
    return route.fulfill({
      path: 'src/cabinet/assets/referral-gift-v2.webp',
      headers: { 'Cache-Control': 'private, max-age=3600' },
    })
  })
  await page.goto('/app')
  const backdrop = page.locator('.avatar-backdrop img')
  for (let visit = 0; visit < 2; visit++) {
    await tab(page, 'Профиль').click()
    await expect(backdrop).toHaveAttribute('src', photo)
    await tab(page, 'Главная').click()
    await expect(page.locator('.avatar')).toHaveCount(0)
  }
  expect(requests).toEqual([photo])
  const updated = photo + '-new'
  await page.evaluate(`window.Telegram.WebApp.initDataUnsafe.user.photo_url = "${updated}"`)
  await tab(page, 'Профиль').click()
  await expect(page.locator('.avatar img')).toHaveAttribute('src', updated)
  await expect(backdrop).toHaveAttribute('src', updated)
  expect(requests).toEqual([photo, updated])
})

test('Если фото Telegram повреждено, в профиле остаётся инициал без фоновой картинки', async ({ page }) => {
  const photo = 'https://example.test/unavailable'
  await telegram(page, photo)
  await page.route(photo, (route) => route.fulfill({ contentType: 'image/png', body: 'invalid' }))
  await page.goto('/app')
  await tab(page, 'Профиль').click()
  await expect(page.locator('.avatar')).toHaveText('А')
  await expect(page.locator('.avatar-backdrop')).toHaveCount(0)
})

test('Ошибка чата оставляет черновик, повтор отправляет только одно сообщение', async ({ page, data }) => {
  data.sendFails = true
  await page.goto('/app')
  await tab(page, 'Поддержка').click()
  await button(page, 'Перейти в чат').click()
  const draft = page.getByLabel('Сообщение', { exact: true })
  const text = 'Уточните, как добавить устройство'
  await draft.fill(text)
  await button(page, 'Отправить').click()
  await expect(page.getByRole('alert')).toContainText('Подождите')
  await expect(draft).toHaveValue(text)
  await button(page, 'Назад').click()
  await button(page, 'Перейти в чат').click()
  await expect(draft).toHaveValue(text)
  data.sendFails = false
  await button(page, 'Отправить').click()
  await expect(page.getByText(text)).toHaveCount(1)
  await expect(draft).toHaveValue('')
  await button(page, 'Позвать менеджера').click()
  await expect(page.getByText('Менеджер приглашён')).toBeVisible()
  await expect
    .poll(() => data.calls.filter((c) => c.path === '/api/support/messages' && c.method === 'GET').length)
    .toBeGreaterThan(2)
  await expect(page.getByText(text)).toHaveCount(1)
  expect(data.messages.filter((m) => m.body === text)).toHaveLength(1)
})

test.describe('Мобильная навигация', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 360, height: 780 } })
  test('Контент прокручивается за нижней панелью, последняя строка доступна целиком', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 640 })
    await telegram(page)
    await page.goto('/app')
    await tab(page, 'Профиль').tap()
    const nav = page.locator('.arc-nav')
    const rows = page.locator('.profile-settings button')
    await expect(rows.last()).toBeVisible()
    await snap(page, 'profile-top')
    const dock = await nav.evaluate((el) => {
      const { top, bottom } = el.getBoundingClientRect()
      return { top, bottom }
    })
    expect(640 - dock.bottom).toBeCloseTo(14 + 13 + 2, 0)
    await page.getByRole('button', { name: /Email/ }).evaluate((el, y) => {
      const row = el.getBoundingClientRect()
      window.scrollBy(0, row.top + row.height / 2 - y)
    }, dock.bottom + 12)
    await snap(page, 'profile-scroll')
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0)
    for (const [x, y] of [[195, dock.bottom + 12], [8, dock.top + 10], [195, dock.top - 4]]) {
      const hitsPage = await page.evaluate(
        ([x, y]) => !!document.elementFromPoint(x, y)?.closest('.arc-page'),
        [x, y],
      )
      expect(hitsPage).toBe(true)
    }
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    await snap(page, 'profile-end')
    await expect(rows.last()).toBeInViewport({ ratio: 0.99 })
    expect(await rows.last().evaluate((el) => el.getBoundingClientRect().bottom)).toBeLessThan(dock.top)
  })

  test('Тап, безопасные области и возврат из шторки', async ({ page }) => {
    await telegram(page)
    await page.goto('/app')
    await tab(page, 'Профиль').tap()
    await expect(tab(page, 'Профиль')).toHaveAttribute('aria-current', 'page')
    await snap(page, 'telegram-profile')
    await page.getByRole('button', { name: /Подписка до/ }).tap()
    await page.locator('.purchase-confirm').tap()
    await expect(page.getByRole('dialog')).toBeVisible()
    await snap(page, 'telegram-payment')
    await page.evaluate('pressBack()')
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await page.evaluate('pressBack()')
    await expect(page.locator('.arc-profile')).toBeVisible()
  })
})
