import { test, expect } from './fixture'

for (const [width, height] of [[320, 568], [360, 600], [390, 844], [430, 932], [768, 745], [1280, 900], [1440, 900], [1920, 1080]]) {
  test(`Графика оплаты · ${width} × ${height}`, async ({ page, data }, info) => {
    data.catalog.payment_methods = { sbp: true, card: true, crypto: true, cryptobot: true }
    data.catalog.usd_rub_kopecks = width === 768 ? null : 8400
    await page.setViewportSize({ width, height })
    await page.goto('/app?screen=tariffs&product=standard&months=3')
    await page.locator('.purchase-confirm').click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('button', { name: /Через приложение банка/ })).toBeVisible()
    await expect(dialog.getByRole('textbox', { name: 'Промокод' })).toBeVisible()
    await expect(dialog.locator('.arc-legal')).toBeInViewport({ ratio: 1 })
    await expect(dialog.locator('.method-options .method-option')).toHaveCount(4)

    await expect(dialog.locator('.method-option .row-label strong')).toHaveText(['СБП', 'Банковская карта', 'Crypto', 'CryptoBot'])

    async function expectContentFits() {
      const overflow = await dialog.locator('.sheet-body').evaluate((body) => ({
        x: body.scrollWidth - body.clientWidth,
        y: body.scrollHeight - body.clientHeight,
      }))
      expect(overflow).toEqual({ x: 0, y: 0 })
    }

    await expect.poll(() => dialog.locator('.method-options img').evaluateAll((images) =>
      images.every((image) => (image as HTMLImageElement).naturalWidth > 0),
    )).toBe(true)
    await expect(dialog.locator('.payment-emblem .payment-sticker')).toHaveAttribute('data-playing', 'true')
    await expect(dialog.locator('.sbp-mark svg')).toBeVisible()
    await expect(dialog.locator('.usd-estimate')).toHaveCount(0)
    await expectContentFits()
    await dialog.screenshot({ path: info.outputPath('methods.png'), animations: 'disabled' })
    const card = dialog.locator('[data-method="card"] img')
    await expect.poll(() => card.evaluate(img => (img as HTMLImageElement).currentSrc)).toMatch(/pay-card-(?!still)/)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await expect.poll(() => card.evaluate(img => (img as HTMLImageElement).currentSrc)).toContain('pay-card-still')
    await page.emulateMedia({ reducedMotion: 'no-preference' })
    await dialog.getByRole('button', { name: /Банковская карта/ }).click()
    await expect(dialog).toHaveAccessibleName('Оплата картой')
    await expect(dialog.locator('.payment-emblem [data-method="card"]')).toBeVisible()
    await expectContentFits()
    await dialog.screenshot({ path: info.outputPath('card.png'), animations: 'disabled' })
    await dialog.getByRole('button', { name: 'К способу оплаты' }).click()
    for (const [label, art, title] of [
      [/USDT/, 'orbit', 'Crypto'],
      [/Оплата криптовалютой/, 'fold', 'CryptoBot'],
    ] as const) {
      const button = dialog.getByRole('button', { name: label })
      const animated = new RegExp(`pay-${art}-.*\\.webp$`)
      const still = /^data:image\/png;base64,|still-.*\.png$/
      const rowImage = button.locator('img')
      const confirmationImage = dialog.locator('.payment-emblem img')
      const currentSrc = (img: HTMLElement | SVGElement) => (img as HTMLImageElement).currentSrc

      await expect.poll(() => rowImage.evaluate(currentSrc)).toMatch(animated)
      await page.emulateMedia({ reducedMotion: 'reduce' })
      await expect.poll(() => rowImage.evaluate(currentSrc)).toMatch(still)
      await page.emulateMedia({ reducedMotion: 'no-preference' })
      await button.click()
      await expect(dialog).toHaveAccessibleName('Оплата ' + title)
      const estimate = dialog.locator('.usd-estimate')
      if (width === 768) await expect(estimate).toHaveCount(0)
      else await expect(estimate).toHaveText('≈ $4,75')
      await expect.poll(() => confirmationImage.evaluate(currentSrc)).toMatch(animated)
      await expectContentFits()
      await dialog.screenshot({ path: info.outputPath(art + '.png'), animations: 'disabled' })

      await page.emulateMedia({ reducedMotion: 'reduce' })
      await expect.poll(() => confirmationImage.evaluate(currentSrc)).toMatch(still)
      await expect.poll(() => confirmationImage.evaluate((img) => (img as HTMLImageElement).naturalWidth)).toBe(256)
      await dialog.screenshot({ path: info.outputPath(art + '-reduced.png'), animations: 'disabled' })
      await page.emulateMedia({ reducedMotion: 'no-preference' })
      await dialog.getByRole('button', { name: 'К способу оплаты' }).click()
    }
    expect(data.issues).toEqual([])
  })
}
