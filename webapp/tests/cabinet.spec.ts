import { test, expect, button, sbpOption, snap, tab, telegram } from './fixture'

test('Mini App показывает знак при загрузке и раскрывает главную только при первом входе', async ({
  page,
}) => {
  await telegram(page)
  let release!: () => void
  const pending = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/status*', async (route) => {
    await pending
    await route.fallback()
  })
  await page.goto('/app', { waitUntil: 'domcontentloaded' })
  const busy = page.locator('.arc-center[aria-busy]')
  await expect(busy.locator('img')).toBeVisible()
  await expect(busy.locator('.arc-brand span')).toBeHidden()
  release()
  const home = page.locator('.page-home')
  await expect(home).toHaveAttribute('data-arrival', 'launch')
  await expect(home.locator('.arc-brand')).toHaveCSS('animation-name', 'arc-lockup')
  await expect(home.locator('.arc-brand img')).toHaveCSS('animation-name', 'arc-mark')
  await expect(home.locator('.arc-brand span')).toHaveText('ArcVPN')
  await snap(page, 'launch')
  await tab(page, 'Друзья').click()
  await tab(page, 'Главная').click()
  await expect(home).toHaveAttribute('data-arrival', 'tab')
  await expect(home.locator('.arc-brand')).toHaveCSS('animation-name', 'none')
})

test('В Telegram уменьшение движения отключает вступление, прямой вход сохраняет маршрут', async ({
  page,
}) => {
  await telegram(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/app')
  await expect(page.locator('.page-home')).toHaveAttribute('data-arrival', 'initial')
  await expect(page.locator('.arc-brand img')).toHaveCSS('animation-name', 'none')
  await expect(page.locator('.home-stats')).toHaveCSS('animation-name', 'none')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/app?screen=connect')
  await expect(page.locator('.page-connect')).toBeVisible()
  await expect(page.locator('.launch-mark')).toHaveCount(0)
})

test('Плавающая панель сохраняет геометрию, цвета и отступ при смене вкладок', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/app')
  const dock = page.locator('.arc-nav')
  const lens = page.locator('.nav-lens')
  await expect(dock).toHaveCSS('background-color', 'rgb(22, 22, 25)')
  await expect(dock).toHaveCSS('border-top', '1px solid rgb(52, 52, 56)')
  await expect(lens).toHaveCSS('background-color', 'rgb(34, 51, 84)')
  await expect(lens).toHaveCSS('box-shadow', 'none')
  await expect(lens).toHaveCSS('transition-duration', '0.26s')
  await expect(tab(page, 'Главная')).toHaveCSS('transition-duration', '0.18s')
  await expect(page.locator('meta[name=theme-color]')).toHaveAttribute('content', '#000000')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  for (const width of [320, 375, 390, 422, 430, 768]) {
    await page.setViewportSize({ width, height: 844 })
    const bounds = (await dock.boundingBox())!
    expect(bounds.height).toBeGreaterThanOrEqual(50)
    if (width === 422) expect(bounds.height).toBeCloseTo(52, 0)
    expect(bounds.width).toBeCloseTo(Math.min(width, 584) * .89, 1)
    expect(bounds.x + bounds.width / 2).toBeCloseTo(width / 2, 1)
    expect(844 - bounds.y - bounds.height).toBeCloseTo(14, 1)
    for (const name of ['Главная', 'Друзья', 'Поддержка', 'Профиль']) {
      const current = tab(page, name)
      await current.click()
      await expect(current).toHaveAttribute('aria-current', 'page')
      await expect(current).toHaveCSS('color', 'rgb(112, 162, 255)')
      await expect(current.locator('svg')).toHaveCSS('width', '22px')
      await expect(dock.locator('button:not(.hot)').first()).toHaveCSS('color', 'rgb(238, 240, 246)')
      const button = (await current.boundingBox())!
      const indicator = (await lens.boundingBox())!
      expect(indicator.width).toBeCloseTo((bounds.width - 8) / 4, 1)
      expect(indicator.height).toBeCloseTo(bounds.height - 8, 1)
      expect(indicator.x).toBeCloseTo(button.x, 1)
      expect(indicator.y).toBeCloseTo(button.y, 1)
    }
  }
})

test('На боковой панели круг остаётся в центре каждой вкладки при разной высоте окна', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/app')
  const lens = page.locator('.nav-lens')
  for (const [width, height] of [
    [900, 560],
    [1024, 675],
    [1280, 900],
  ]) {
    await page.setViewportSize({ width, height })
    for (const name of ['Главная', 'Друзья', 'Поддержка', 'Профиль']) {
      const target = tab(page, name)
      await target.click()
      await expect(target).toHaveAttribute('aria-current', 'page')
      const slot = (await target.boundingBox())!
      const circle = (await lens.boundingBox())!
      expect(Math.abs(circle.width - circle.height)).toBeLessThan(0.1)
      expect(Math.abs(circle.x + circle.width / 2 - (slot.x + slot.width / 2))).toBeLessThan(0.5)
      expect(Math.abs(circle.y + circle.height / 2 - (slot.y + slot.height / 2))).toBeLessThan(0.5)
    }
  }
})

for (const [width, height] of [
  [360, 800],
  [390, 844],
  [768, 1024],
  [1280, 900],
  [1600, 1000],
]) {
  test('Реальный путь кабинета и основные экраны · ' + width, async ({ page, data }) => {
    await page.setViewportSize({ width, height })
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
    await page.goto('/app')
    await expect(page.getByRole('heading', { name: '331 день' })).toBeVisible()
    await expect(page.locator('.home-stats')).toContainText('40 ГБ')
    await expect(page.locator('.page-home')).toHaveAttribute('data-arrival', 'initial')
    await expect(page.locator('.home-stats svg')).toHaveCount(2)
    for (const icon of await page.locator('.home-stats svg').all()) {
      await expect(icon).toHaveCSS('color', 'rgb(91, 140, 255)')
    }
    await expect(page.locator('.arc')).toHaveCSS('background-color', 'rgb(0, 0, 0)')
    await expect(page.locator('.arc-home .secondary')).toHaveCSS('box-shadow', 'none')
    await expect(page.locator('.arc-home .secondary')).toHaveCSS('background-color', 'rgb(22, 22, 25)')
    const buttons = page.locator('.home-stats button, .arc-home .arc-actions button')
    await expect(buttons).toHaveCount(4)
    expect(
      await buttons.evaluateAll((items) =>
        items.every((el) => parseFloat(getComputedStyle(el).borderTopLeftRadius) >= el.clientHeight / 2),
      ),
    ).toBeTruthy()
    await snap(page, 'home')
    const lens = page.locator('.nav-lens')
    const lensAppearance = () =>
      lens.evaluate((el) => {
        const style = getComputedStyle(el)
        return [style.background, style.boxShadow, style.backdropFilter, style.filter]
      })
    const resting = await lensAppearance()
    const box = (await page.locator('.nav-track').boundingBox())!
    const desktop = width >= 900
    expect(box.height > box.width).toBe(desktop)
    const point = (index: number) => ({
      x: box.x + box.width * (desktop ? 0.5 : (index + 0.5) / 4),
      y: box.y + box.height * (desktop ? (index + 0.5) / 4 : 0.5),
    })
    await page.mouse.move(point(0).x, point(0).y)
    await page.mouse.down()
    await page.waitForTimeout(210)
    await expect(page.locator('.arc-nav')).toHaveClass(/is-lifted/)
    expect(await lensAppearance()).toEqual(resting)
    await page.mouse.move(point(1).x, point(1).y, { steps: 4 })
    expect(await lensAppearance()).toEqual(resting)
    if (desktop) {
      const rect = (await lens.boundingBox())!
      expect(Math.abs(rect.width - rect.height)).toBeLessThan(0.1)
    }
    await page.mouse.move(point(3).x, point(3).y, { steps: 10 })
    await page.mouse.up()
    await expect(tab(page, 'Профиль')).toHaveAttribute('aria-current', 'page')
    await expect(page.locator('.profile-metrics time')).toHaveText('08.11.2025')
    await expect(page.locator('.profile-metrics > *')).toHaveCount(2)
    await expect(page.locator('.profile-actions,.invite-row,.status-dot')).toHaveCount(0)
    await expect(page.locator('.nav-track button svg')).toHaveCount(4)
    await expect(page.locator('.nav-track')).toHaveText('')
    await snap(page, 'profile')
    expect(await lensAppearance()).toEqual(resting)
    if (!desktop) {
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
      const last = (await button(page, 'Выйти из аккаунта').boundingBox())!
      expect(last.y + last.height).toBeLessThan((await page.locator('.arc-nav').boundingBox())!.y)
      await snap(page, 'settings')
      await page.evaluate(() => window.scrollTo(0, 0))
    }
    await expect(page.locator('.metric-bonus')).toContainText('30 дней')
    await expect(page.locator('.arc-profile')).not.toContainText(String(data.account.telegram_id))
    await page.locator('.metric-bonus').click()
    await expect(page.locator('.arc-friends')).toBeVisible()
    await tab(page, 'Профиль').click()
    await page
      .locator('.profile-settings')
      .getByRole('button', { name: /Устройства/ })
      .click()
    await expect(page.locator('.device-item').first()).toBeVisible()
    await button(page, 'Назад').click()
    await page
      .locator('.profile-settings')
      .getByRole('button', { name: /Автопродление/ })
      .click()
    await expect(page.getByText('Следующее списание')).toBeVisible()
    await button(page, 'Назад').click()
    await page.locator('.profile-settings').getByRole('button', { name: /Email/ }).click()
    await expect(page.getByLabel('Email')).toBeVisible()
    await button(page, 'Назад').click()
    await button(page, 'Соглашение и конфиденциальность').click()
    await expect(page.locator('a[href$="#privacy"]')).toBeVisible()
    await button(page, 'Назад').click()
    await tab(page, 'Друзья').click()
    await expect(page.locator('.art-phone img').first()).toBeVisible()
    await expect(page.locator('.arc-friends > p').first()).toContainText('20 дней')
    await snap(page, 'friends')
    await button(page, 'Для Telegram').click()
    await expect(page.locator('.arc-link')).toContainText('t.me')
    await button(page, 'Показать QR-код').click()
    await expect(page.getByRole('dialog').getByRole('img', { name: 'QR-код приглашения' })).toHaveAttribute(
      'src',
      /^data:image\/png/,
    )
    await page.keyboard.press('Escape')
    await expect(button(page, 'Показать QR-код')).toBeFocused()
    await tab(page, 'Поддержка').click()
    await snap(page, 'support')
    await expect(page.getByRole('button', { name: /Скопировать ID/ })).toHaveCount(0)
    await button(page, 'Как управлять автопродлением?').click()
    await expect(page.getByText(/Откройте «Профиль»/)).toBeVisible()
    await button(page, 'Перейти в чат').click()
    await expect(page.getByText('Здравствуйте! Чем помочь?')).toBeVisible()
    const topic = button(page, 'Выбрать тему')
    await expect(topic).toHaveText('Выбрать тему')
    expect((await topic.boundingBox())!.y).toBeLessThan((await page.locator('.composer').boundingBox())!.y)
    await snap(page, 'chat-ready')
    await button(page, 'Выбрать тему').click()
    await page.getByRole('dialog').getByText('VPN не подключается').click()
    await expect(page.getByRole('textbox')).toHaveValue(/Здравствуйте/)
    await button(page, 'Отправить').click()
    await expect(page.locator('.outgoing')).toHaveCount(1)
    await button(page, 'Позвать менеджера').click()
    await expect(page.getByText('Менеджер приглашён')).toBeVisible()
    await snap(page, 'chat')
    await button(page, 'Назад').click()
    await tab(page, 'Главная').focus()
    await page.keyboard.press('Enter')
    await button(page, 'Продлить подписку').click()
    await expect(page.locator('.arc-plan[aria-pressed=true]')).toContainText('399')
    await snap(page, 'purchase')
    await page.locator('.purchase-confirm').click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await expect(page.locator('.method-option')).toHaveCount(2)
    await expect(page.locator('.method-option').nth(1)).toContainText('Банковская карта')
    await expect(page.locator('.payment-emblem .payment-sticker svg')).toBeVisible()
    await snap(page, 'payment')
    await expect(page.locator('.pay-now')).toHaveCount(0)
    await sbpOption(page).click()
    await expect(page.getByRole('dialog')).toHaveAccessibleName('Оплата по СБП')
    await expect(page.locator('.payment-emblem .payment-sticker svg')).toBeVisible()
    await snap(page, 'payment-sbp')
    await page.getByRole('switch').click()
    await button(page, 'К способу оплаты').click()
    await sbpOption(page).click()
    await expect(page.getByRole('switch')).not.toBeChecked()
    expect(data.calls.filter((c) => c.path.startsWith('/api/payments/'))).toHaveLength(0)
    await page.getByRole('switch').click()
    await expect(page.getByRole('switch')).toBeChecked()
    await snap(page, 'payment-renew')
    if (!desktop) {
      const grab = (await page.locator('.sheet-head').boundingBox())!
      await page.mouse.move(grab.x + grab.width / 2, grab.y + 10)
      await page.mouse.down()
      await page.mouse.move(grab.x + grab.width / 2, grab.y + 145, { steps: 10 })
      await page.mouse.up()
    } else {
      await page.keyboard.press('Escape')
      await expect(page.getByRole('dialog')).toHaveAccessibleName('Способ оплаты')
      await page.keyboard.press('Escape')
    }
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.locator('.purchase-confirm')).toBeFocused()
    await button(page, 'Создать свой тариф').click()
    await expect(page.locator('.price-summary')).toContainText('399')
    await snap(page, 'custom')
    await button(page, 'Назад').click()
    await button(page, 'Докупить трафик или устройства').click()
    await snap(page, 'addons')
    await button(page, 'Назад').click()
    await button(page, 'Назад').click()
    await button(page, 'Подключить VPN').click()
    await snap(page, 'connect')
    await page.getByRole('button', { name: /iPhone/ }).click()
    await expect(page.locator('.app-choice')).toBeVisible()
    await snap(page, 'clients')
  })
}

test('Элементы управления с клавиатуры, reduced motion и смена направления', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/app/')
  await tab(page, 'Главная').focus()
  await page.keyboard.press('Tab')
  await expect(tab(page, 'Друзья')).toBeFocused()
  expect(
    await tab(page, 'Друзья').evaluate(
      (el) => el.matches(':focus-visible') && getComputedStyle(el).outlineStyle !== 'none',
    ),
  ).toBeTruthy()
  await page.keyboard.press('Space')
  await expect(page.locator('.arc-friends')).toBeVisible()
  expect(await page.locator('.arc-page').evaluate((el) => getComputedStyle(el).animationName)).toBe('none')
  await expect(page.locator('.art-phone > img')).toBeVisible()
  await page.setViewportSize({ width: 1280, height: 800 })
  const lens = (await page.locator('.nav-lens').boundingBox())!
  const target = (await tab(page, 'Друзья').boundingBox())!
  expect(Math.abs(lens.y + lens.height / 2 - (target.y + target.height / 2))).toBeLessThan(0.5)
  await page.mouse.move(target.x + 30, target.y + 20)
  await page.mouse.down()
  await page.mouse.move(target.x + 30, target.y + 170, { steps: 4 })
  await page.locator('.arc-nav').dispatchEvent('pointercancel', { pointerId: 1 })
  await page.mouse.up()
  await expect(tab(page, 'Друзья')).toHaveAttribute('aria-current', 'page')
})

test('Telegram, безопасные области, уведомления, импорт и системный возврат', async ({ page, data }) => {
  await telegram(page)
  await page.goto('/app/?screen=connect')
  await expect(page.locator('.arc-connect')).toBeVisible()
  expect(data.calls.find((c) => c.path === '/api/status')?.init).toBeTruthy()
  expect(await page.locator('.arc').evaluate((el) => getComputedStyle(el).paddingLeft)).toBe('4px')
  expect(
    await page.locator('.arc-page').evaluate((el) => parseFloat(getComputedStyle(el).paddingTop)),
  ).toBeGreaterThan(60)
  await page.getByRole('button', { name: /Android/ }).click()
  await button(page, 'Установить Happ (APK)').click()
  expect(await page.evaluate('tgCalls.at(-1)')).toContain('/happ-android/releases/latest/download/Happ.apk')
  await page.getByRole('button', { name: /INCY/ }).click()
  await button(page, 'Установить INCY').click()
  expect(await page.evaluate('tgCalls.at(-1)')).toContain('id=llc.itdev.incy')
  await button(page, 'К импорту подписки').click()
  await button(page, 'Импортировать в INCY').click()
  expect(await page.evaluate('tgCalls.some(url=>url.includes("client=incy"))')).toBeTruthy()
  await page.evaluate('pressBack()')
  await expect(page.locator('.app-choice')).toBeVisible()
  await page.evaluate('pressBack()')
  await expect(button(page, 'Скопировать ссылку подписки')).toBeVisible()
  await page.evaluate('pressBack()')
  await tab(page, 'Профиль').click()
  await expect(button(page, 'Выйти из аккаунта')).not.toBeVisible()
  await button(page, 'Уведомления').click()
  await page.getByRole('switch').nth(1).click()
  await expect.poll(() => data.preferences.traffic).toBeTruthy()
  data.rejectPreference = true
  await page.getByRole('switch').first().click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByRole('switch').first()).toHaveAttribute('aria-checked', 'true')
  await page.evaluate('pressBack()')
  await page.getByRole('button', { name: /Подписка до/ }).click()
  await page.locator('.purchase-confirm').click()
  await page.evaluate('pressBack()')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('.arc-purchase')).toBeVisible()
  await page.evaluate('pressBack()')
  await expect(page.locator('.arc-profile')).toBeVisible()
})

test('Telegram обрабатывает возврат сразу после смены шага', async ({ page }) => {
  await telegram(page)
  await page.goto('/app/?screen=connect')
  await page.getByRole('button', { name: /Android/ }).click()
  await button(page, 'К импорту подписки').click()
  await expect(page.getByRole('heading', { name: /Откройте/ })).toBeVisible()
  // Press back on each committed screen, including the frame before passive effects run.
  await page.evaluate(() => {
    const back = (window as Window & typeof globalThis & { pressBack(): void }).pressBack
    const steps = document.querySelector('.arc-steps')!
    const observer = new MutationObserver(() => {
      if (steps.getAttribute('aria-label') === 'Шаг 1 из 3') observer.disconnect()
      back()
    })
    observer.observe(steps, { attributes: true, attributeFilter: ['aria-label'] })
    back()
  })
  await expect(page.locator('.arc-home')).toBeVisible()
})

test('Лендинг на Svelte и прежняя точка входа импорта', async ({ page, data }) => {
  await page.goto('/')
  await expect(page.locator('.landing h1')).toBeVisible()
  await expect(page.locator('.arc')).toHaveCount(0)
  expect(data.calls.every((c) => c.path.startsWith('/api/public/'))).toBeTruthy()
  expect(data.loaded.some((f) => f.includes('LandingPage-'))).toBeTruthy()
  const response = await page.request.get('/app/assets/import-incy-v1.js')
  expect(response.ok()).toBeTruthy()
  expect(response.headers()['content-type']).toContain('javascript')
})
