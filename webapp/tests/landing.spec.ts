import { test, expect, button } from './fixture'

for (const width of [320, 360, 390, 430, 768, 1440, 1920]) {
  test(`Лендинг, ${width}px — переходы, демонстрация и тарифы`, async ({ page, data }) => {
    await page.setViewportSize({ width, height: width < 400 ? 700 : 900 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.goto('/')
    const menu = page.locator('header .menu')
    const links = page.locator('#sections')
    await expect(page.locator('.landing h1')).toBeVisible()
    await expect(page.locator('.scene .objects img').first()).toHaveCSS('animation-name', 'none')
    await expect(page.locator('.hero .primary')).toHaveAttribute('href', '/app')
    await expect(page.locator('.terms')).toContainText('78 ₽ в месяц при оплате за год')
    await expect(page.locator('.trial a').first()).toHaveAttribute('href', 'https://t.me/example')
    await expect(page.locator('.trial a').last()).toHaveAttribute('href', '/app')
    await expect(page.locator('.hero picture img')).toHaveJSProperty('complete', true)
    expect(await page.locator('.hero picture img').evaluate((e: HTMLImageElement) => e.naturalWidth)).toBeGreaterThan(0)
    const marks = page.locator('.platforms use')
    await expect(marks).toHaveCount(4)
    for (const mark of await marks.all()) {
      // A broken SVG reference still reserves space in the row.
      const bounds = await mark.evaluate((node: SVGUseElement) => {
        const { width, height } = node.getBBox()
        return [width, height]
      })
      expect(Math.min(...bounds)).toBeGreaterThan(12)
    }
    const tops = await page.locator('.platforms span').evaluateAll(items =>
      items.map(item => Math.round(item.getBoundingClientRect().top)),
    )
    expect(new Set(tops).size).toBe(1)
    if (width > 960) {
      const more = links.getByRole('button', { name: 'Ещё' })
      await more.click()
      await expect(links.getByText('Пробный доступ')).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(more).toBeFocused()
      await expect(more).toHaveAttribute('aria-expanded', 'false')
      await more.click()
      await page.locator('.landing h1').click({ position: { x: 10, y: 30 } })
      await expect(links.locator('#more-links')).toBeHidden()
      await page.locator('.login').hover()
      await expect(page.locator('.qr img')).toHaveAttribute('src', /^data:image\/png/)
      await page.keyboard.press('Escape')
      await expect(page.locator('.qr')).toHaveCount(0)
    } else {
      await menu.focus()
      await page.keyboard.press('Enter')
      await expect(links.locator('a').first()).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(menu).toBeFocused()
      await expect(links).toBeHidden()
      await menu.click()
      await expect(links.getByText('Пробный доступ')).toBeVisible()
    }
    await links.getByText('Подключение').click()
    await expect(page).toHaveURL(/#apps$/)
    if (width <= 960) await expect(links).toBeHidden()
    const tour = page.locator('#steps button')
    await expect(tour).toHaveCount(3)
    const platforms = page.locator('.platforms button')
    for (const [i, text] of ['Windows', 'Linux', 'Google Play', 'App Store'].entries()) {
      await platforms.nth(i).click()
      await expect(platforms.nth(i)).toHaveAttribute('aria-pressed', 'true')
      await expect(tour.nth(1)).toHaveAttribute('aria-pressed', 'true')
      await expect(tour.nth(1).locator('.detail')).toContainText(text)
    }
    for (const i of [1, 2, 0]) {
      await tour.nth(i).click()
      await expect(tour.nth(i)).toHaveAttribute('aria-pressed', 'true')
      await expect(page.locator('#sample img[aria-hidden=false]')).toHaveCount(1)
      await expect(page.locator('#sample img').nth(i)).toHaveCSS('opacity', '1')
    }
    await page.locator('.actions .quiet').click()
    await expect(page).toHaveURL(/#tariffs$/)
    const plans = page.locator('.compare article')
    await expect(plans.first().locator('strong')).toHaveCSS('animation-name', 'none')
    for (const [i, period] of [1, 3, 6, 12].entries()) {
      await page.locator('.period-control button').nth(i).click()
      await expect(plans).toHaveCount(3)
      for (const [idx, plan] of data.catalog.tariffs.filter(t => t.period_months === period).entries()) {
        await expect(plans.nth(idx).locator('strong')).toHaveText(Math.round(plan.price_rub / period) + ' ₽')
        if (period > 1) {
          await expect(plans.nth(idx).locator('small')).toContainText(plan.price_rub.toLocaleString('ru-RU') + ' ₽')
        }
      }
    }
    expect(data.calls.some(c => c.path.includes('custom-tariff-quote'))).toBe(false)
    await page.locator('summary').click()
    await button(page, 'На одно устройство больше').click()
    await page.locator('.custom-period button').nth(3).click()
    await button(page, '225 ГБ').click()
    await expect(page.locator('.quote strong')).toHaveText('850 ₽')
    await expect(page.locator('.custom-result a')).toHaveAttribute('href', '/app?screen=custom-tariff&months=12&devices=4&lte=225')
    await page.locator('#device-limit').press('Home')
    await expect(button(page, 'На одно устройство меньше')).toBeDisabled()
    await page.locator('#device-limit').press('End')
    await expect(button(page, 'На одно устройство больше')).toBeDisabled()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
    expect(await page.locator('main :is(h1,h2,h3,button,.action,summary,.custom-layout,.compare,.access)').evaluateAll(
      items => items.filter(e => e.scrollWidth > e.clientWidth + 2 && e.clientWidth).map(e => e.textContent?.slice(0, 40)),
    )).toEqual([])
    await page.locator('summary').click()
    const questions = page.locator('.answers button')
    for (const q of await questions.all()) {
      await q.click()
      await expect(q).toHaveAttribute('aria-expanded', 'true')
      await expect(page.locator('.answers p')).toHaveCount(1)
    }
    await questions.last().click()
    await expect(page.locator('.answers p')).toHaveCount(0)
    await page.locator('footer .brand').click()
    await expect(page).toHaveURL(/#top$/)
    expect(data.calls.every(c => c.path.startsWith('/api/public/'))).toBeTruthy()
    await plans.nth(1).locator('button').click()
    await expect(page).toHaveURL(/\/app\?screen=tariffs&product=standard&months=12$/)
  })
}

test('Сбои каталога и расчёта не блокируют вход и повторную попытку', async ({ page }) => {
  await page.route('**/api/public/tariffs', route => route.fulfill({ status: 503 }), { times: 1 })
  await page.goto('/#tariffs')
  await expect(page.locator('.catalog a')).toHaveAttribute('href', '/app')
  await button(page, 'Попробовать снова').click()
  await expect(page.locator('.compare article')).toHaveCount(3)
  await page.route('**/api/public/custom-tariff-quote?*', route => route.fulfill({ status: 503 }), { times: 1 })
  await page.locator('summary').click()
  await expect(page.locator('.quote')).toContainText('Цена недоступна')
  await button(page, 'Повторить расчёт').click()
  await expect(page.locator('.quote strong')).toHaveText('399 ₽')
  await button(page, '175 ГБ').click()
  await expect(page.locator('.quote')).toHaveAttribute('aria-busy', 'true')
  await page.waitForRequest('**/api/public/custom-tariff-quote?*')
  await button(page, '500 ГБ').click()
  await expect(page.locator('.quote strong')).toHaveText('1 737 ₽')
})
