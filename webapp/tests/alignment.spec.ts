import { test, expect, button, snap, tab, telegram } from './fixture'

for (const [width, height] of [
  [320, 568], [360, 800], [390, 844], [430, 932], [768, 1024], [1440, 900], [1920, 1080],
]) {
  test(`Центрирование разделов · ${width}`, async ({ page }) => {
    const mini = width !== 360 && width !== 1440
    if (mini) await telegram(page)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.setViewportSize({ width, height })

    async function check(name: string) {
      const current = name === 'custom-tariff' ? 'tariffs' : name
      const main = page.locator('.page-' + current)
      await expect(main).toBeVisible()
      if (['tariffs', 'custom-tariff', 'addons'].includes(name)) {
        await expect(main.locator('.purchase-confirm')).toBeVisible()
      }
      if (name === 'custom-tariff') await expect(main.locator('.price-summary strong')).toContainText('₽')
      await snap(page, 'center-' + name)
      const bounds = await main.evaluate((el, tg) => {
        const nav = document.querySelector('.arc-nav')?.getBoundingClientRect()
        const boxes = Array.from(el.children).map((child) => child.getBoundingClientRect()).filter((r) => r.height)
        const top = boxes[0].top - (tg ? 60 : 0)
        const end = nav && innerWidth < 900 ? nav.top : innerHeight - (tg ? 15 : 0)
        const bottom = end - boxes.at(-1)!.bottom + document.documentElement.scrollHeight - innerHeight
        const rect = el.getBoundingClientRect()
        const center = (rect.left + rect.right) / 2
        return {
          offset: Math.abs(top - bottom),
          margin: Math.min(top, bottom),
          horizontal: Math.max(...boxes.map((r) => Math.abs((r.left + r.right) / 2 - center))),
        }
      }, mini)
      expect(bounds.offset, name).toBeLessThan(2)
      expect(bounds.margin, name).toBeGreaterThan(0)
      expect(bounds.horizontal, name).toBeLessThan(1)
    }

    await page.goto('/app')
    await check('home')
    await tab(page, 'Друзья').click()
    await check('friends')
    await tab(page, 'Поддержка').click()
    await check('support')
    await tab(page, 'Профиль').click()
    await check('profile')
    await button(page, 'Соглашение и конфиденциальность').click()
    await check('agreement')
    if (mini) {
      await page.evaluate('pressBack()')
      await page.getByRole('button', { name: /Уведомления/ }).click()
      await check('notifications')
    }
    for (const screen of ['devices', 'email', 'billing', 'connect', 'custom-tariff', 'tariffs', 'addons']) {
      await page.goto('/app?screen=' + screen)
      await check(screen)
      if (screen === 'tariffs') {
        const prices = await page.locator('.arc-plan strong').evaluateAll((els) =>
          els.map((el) => el.getBoundingClientRect().top),
        )
        const lines = await page.locator('.arc-plan small').evaluateAll((els) =>
          els.map((el) => Math.round(el.clientHeight / parseFloat(getComputedStyle(el).lineHeight))),
        )
        expect(lines).toEqual([1, 1, 1, 1])
        expect(prices).toHaveLength(4)
        expect(prices[0]).toBe(prices[1])
        expect(prices[2]).toBe(prices[3])
      }
    }
    await expect(page.locator('.purchase-confirm')).toHaveCSS('justify-content', 'center')
    await page.locator('.arc-chips.packs button').first().click()
    await expect(page.locator('.purchase-confirm')).toHaveCSS('justify-content', 'space-between')
  })
}
