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

test('Профиль без Telegram, длинные значения, просроченный доступ и пустой аккаунт', async ({
  page,
  data,
}) => {
  Object.assign(data.account, {
    telegram_id: 450000012345678,
    username: '',
    first_name: '',
    email_verified: true,
    email: 'alexandra.sergeevna.verylongname@example.test',
    identity_source: 'email',
  })
  data.status.telegram_id = data.account.telegram_id
  Object.assign(data.status.keys[0], {
    is_active: false,
    expires_at_unix: Math.floor(Date.now() / 1000) - 86400,
  })
  await page.setViewportSize({ width: 320, height: 650 })
  await page.goto('/app')
  await expect(page.getByText('Подписка не активна')).toBeVisible()
  await snap(page, 'expired')
  await tab(page, 'Профиль').click()
  await expect(page.locator('.arc-profile')).not.toContainText('450000012345678')
  await snap(page, 'profile-long')
  await page.getByRole('button', { name: /Email alexandra/ }).click()
  await expect(button(page, 'Отвязать email')).toHaveCount(0)
  await expect(page.getByText(/единственный способ входа/)).toBeVisible()
  await snap(page, 'only-email')
  data.status.keys = []
  data.devices.devices = []
  await page.reload()
  await expect(page.getByText('Нет активной подписки')).toBeVisible()
  await button(page, 'Подключить VPN').click()
  await expect(button(page, 'Скопировать ссылку подписки')).toHaveCount(0)
  await snap(page, 'connect-empty')
  await page.setViewportSize({ width: 900, height: 700 })
  await button(page, 'Назад').click()
  await tab(page, 'Профиль').click()
  await snap(page, 'profile-long')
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
