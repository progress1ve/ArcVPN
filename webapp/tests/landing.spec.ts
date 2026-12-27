import { test, expect, button } from './fixture'

for (const width of [320, 360, 390, 430, 768, 1440, 1920]) {
  test(`Лендинг, ${width}px — переходы, демонстрация и тарифы`, async ({ page, data }) => {
    await page.setViewportSize({ width, height: width < 400 ? 700 : 900 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.goto('/')
    const menu = page.locator('header .menu')
    const links = page.locator('#sections')
    await expect(page.locator('.landing h1')).toBeVisible()
    const lines = await page.locator('.landing h1').evaluate(async el => {
      await document.fonts.ready
      return Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight))
    })
    expect(lines).toBe(width <= 430 ? 3 : 2)
    await expect(page.locator('.scene .medal').first()).toHaveCSS('animation-name', 'none')
    await expect(page.locator('.hero .sky').evaluate(el => getComputedStyle(el, '::after').animationName)).resolves.toBe('none')
    const medals = page.locator('.scene .objects img')
    await expect(medals).toHaveCount(6)
    await expect.poll(() => medals.evaluateAll(images => images.every(img =>
      img instanceof HTMLImageElement && img.naturalWidth === 640 && img.naturalHeight === 640
    ))).toBe(true)
    const primary = page.locator('.hero .primary')
    await expect(primary.locator('span').first()).toHaveCSS('color', 'rgb(7, 27, 73)')
    await expect(primary).toHaveAttribute('href', '/app')
    const gaps = await primary.evaluate(el => {
      const outer = el.getBoundingClientRect()
      const badge = el.querySelector('span')!.getBoundingClientRect()
      return [badge.left - outer.left, badge.top - outer.top, outer.bottom - badge.bottom]
    })
    expect(Math.max(...gaps) - Math.min(...gaps)).toBeLessThan(.1)
    await expect(page.locator('.terms')).toContainText('78 ₽ в месяц при оплате за год')
    await expect(page.locator('.trial a').first()).toHaveAttribute('href', 'https://t.me/example')
    await expect(page.locator('.trial a').last()).toHaveAttribute('href', '/app')
    await expect(page.locator('.hero picture img')).toHaveJSProperty('complete', true)
    expect(await page.locator('.hero picture img').evaluate((e: HTMLImageElement) => e.naturalWidth)).toBeGreaterThan(0)
    await expect(page.locator('footer .action, .faq .support, #sample .playback')).toHaveCount(0)
    await expect(page.locator('footer a[href="/app"]')).toHaveText('Личный кабинет')
    await expect(page.locator('footer a[href="/legal/user-agreement"]')).toBeVisible()
    await expect(page.locator('.access .action').first()).toHaveCSS('box-shadow','none')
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

test('Меню «Ещё» открывается при наведении и сохраняет управление с клавиатуры', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  const more = page.locator('.more button')
  const list = page.locator('#more-links')
  const first = list.getByText('Пробный доступ')
  await more.hover()
  await expect(more).toHaveAttribute('aria-expanded', 'true')
  await expect(more).not.toBeFocused()
  await first.hover()
  await page.waitForTimeout(200)
  await expect(list).toBeVisible()
  await page.locator('h1').hover()
  await expect(list).toBeHidden()

  await more.hover()
  await more.click()
  await expect(list).toBeVisible()
  await more.click()
  await expect(list).toBeHidden()
  await page.mouse.move(10, 300)
  await more.press('Enter')
  await page.keyboard.press('Tab')
  await expect(first).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(more).toBeFocused()
  await expect(list).toBeHidden()

  await more.hover()
  await page.locator('.login').hover()
  await expect(list).toBeHidden()
  const code = page.locator('.qr img')
  await expect(code).toBeVisible()
  await code.hover()
  await expect(code).toHaveCSS('width', '186px')
  expect(await code.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(500)
  await more.hover()
  await expect(code).toHaveCount(0)
  await expect(list).toBeVisible()
})

test('Открытый QR меняет тему вместе с «Ещё» и сохраняет белое поле', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  const login = page.locator('.login')
  const panel = login.locator('.qr')
  await login.hover()
  await expect(panel).toBeVisible()
  const original = await panel.boundingBox()
  const white = 'rgb(255, 255, 255)'
  const graphite = 'rgb(22, 22, 25)'
  await expect(panel).toHaveCSS('background-color', white)
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
  await expect(panel).toHaveCSS('background-color', graphite)
  await expect(panel).toHaveCSS('color', 'rgb(247, 249, 255)')
  await expect(login).toHaveCSS('filter', 'none')
  await expect(panel.locator('.code')).toHaveCSS('background-color', white)
  await expect(panel.locator('.code')).toHaveCSS('padding', '26px')
  expect(await panel.boundingBox()).toEqual(original)

  await page.locator('.more button').hover()
  await expect(page.locator('#more-links')).toHaveCSS('background-color', graphite)
  await page.keyboard.press('Escape')
  await login.focus()
  await expect(panel).toHaveCSS('background-color', graphite)
  await page.evaluate(() => window.scrollTo(0, 0))
  await expect(panel).toHaveCSS('background-color', white)
  await expect(panel).toHaveCSS('color', 'rgb(16, 21, 38)')
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
})

test('Быстрый проход курсора не прерывает знак, меню и QR плавно закрываются', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  const brand = page.locator('header .brand')
  const logo = brand.locator('img')
  await brand.hover()
  await page.mouse.move(8, 200)
  await expect(logo).toHaveClass(/folding/)
  await expect(logo).not.toHaveClass(/folding/)
  await expect(logo).toHaveCSS('transform', 'none')
  for (const [trigger, panel] of [['.more button', '#more-links'], ['.login', '.qr']]) {
    const opener = page.locator(trigger)
    const popup = page.locator(panel)
    await opener.hover()
    await expect(popup).toHaveCSS('opacity', '1')
    await page.mouse.move(8, 200)
    await page.waitForFunction(selector => {
      const el = document.querySelector(selector)
      if (!el) return false
      const opacity = Number(getComputedStyle(el).opacity)
      return opacity < .98 && opacity > .02
    }, panel)
    await opener.hover()
    await expect(popup).toHaveCount(1)
    await expect(popup).toHaveCSS('opacity', '1')
    await page.mouse.move(8, 200)
    await expect(popup).toBeHidden()
  }
})

test('У кнопки первого дня при наведении меняется контур без сдвига стрелки', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  const cta = page.locator('.actions .primary')
  const arrow = cta.locator('.arc-icon')
  await expect(cta).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
  await cta.hover()
  await expect(cta).toHaveCSS('border-top-color', 'rgb(255, 255, 255)')
  await expect(cta).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
  await expect(arrow).toHaveCSS('transform', 'none')
  const light = () => cta.evaluate(el => getComputedStyle(el, '::before').backgroundImage)
  const center = await light()
  expect(center).toContain('radial-gradient')
  await cta.hover({ position: { x: 50, y: 12 } })
  expect(await light()).not.toBe(center)
  const logo = page.locator('header .brand img')
  await logo.hover()
  await expect(logo).not.toHaveCSS('animation-name', 'none')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(logo).toHaveCSS('animation-name', 'none')
  await cta.hover()
  expect(await light()).toBe('none')
  await page.mouse.move(0, 0)
  await expect(cta).not.toHaveCSS('border-top-color', 'rgb(255, 255, 255)')
})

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

test('Обложка следует за прокруткой в обе стороны и отключает движение по запросу', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  const model = page.locator('.scene .model')
  await model.evaluate(async el => {
    await document.fonts.ready
    await Promise.all(el.getAnimations().map(anim => anim.finished))
  })
  const frame = (part: number) => model.evaluate(async (el, part) => {
    window.scrollTo({ top: part * el.clientHeight, behavior: 'instant' })
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    // Wheel steps are interpolated. Measure once the physical pose has settled.
    const expected = Math.min(1, window.scrollY / (.97 * el.clientHeight))
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const current = () => Number(el.parentElement!.style.getPropertyValue('--in'))
      const deadline = performance.now() + 1500
      while (current() !== expected && performance.now() < deadline)
        await new Promise(resolve => requestAnimationFrame(resolve))
      if (current() !== expected) throw new Error('Поворот телефона не завершился')
    }
    const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect()
    const phone = box('.phone')
    const left = box('.share')
    return {
      y: Math.round(phone.top),
      x: Math.round(phone.left),
      width: Math.round(phone.width),
      card: Math.round(left.width),
      clear: left.right < phone.left && box('.total').left > phone.right && box('.help').left > phone.right,
      edge: Math.round(box('header').bottom),
    }
  }, part)
  const start = await frame(0)
  const middle = await frame(.48)
  const end = await frame(1)
  expect(start.card).toBe(0)
  expect(Math.abs(middle.y - start.y)).toBeLessThan(28)
  expect(middle.card).toBeGreaterThan(0)
  expect(end.card).toBeGreaterThan(middle.card)
  expect(end.width).toBeLessThan(start.width)
  expect(end.clear).toBe(true)
  expect(end.y).toBeGreaterThan(end.edge)
  expect(await frame(.48)).toEqual(middle)
  expect(await frame(0)).toEqual(start)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.pin')).toHaveCSS('position', 'relative')
  const still = await frame(0)
  expect((await frame(.4)).card).toBe(still.card)
  expect(still.clear).toBe(true)
})

test.describe('Корпус телефона', () => {
  test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

  for (const fallback of [false, true]) {
    test(`Во фронтальном положении видны все четыре клавиши · ${fallback ? 'Canvas' : 'WebGL'}`, async ({ page }) => {
      if (fallback) {
        await page.addInitScript(() => {
          HTMLCanvasElement.prototype.getContext = new Proxy(HTMLCanvasElement.prototype.getContext, {
            apply(target, self, args) {
              return args[0] === 'webgl2' ? null : Reflect.apply(target, self, args)
            },
          })
        })
      }
      await page.goto('/')
      const model = page.locator('.scene .model')
      await model.evaluate(async el => {
        await document.fonts.ready
        await el.querySelector('img')!.decode()
        window.scrollTo({ top: el.clientHeight, behavior: 'instant' })
      })
      await expect(model).toHaveClass(/upright/)
      const gpu = await page.evaluate(() => !!document.createElement('canvas').getContext('webgl2'))
      const surface = model.locator(gpu ? '.handset' : '.preview')
      await expect(surface).toBeVisible()
      expect(await surface.evaluate((el: HTMLCanvasElement) => el.width / el.clientWidth)).toBeGreaterThan(1.95)

      // Sample the composited silhouette, including any clipping or occlusion.
      await page.addStyleTag({ content: '.scene .model { background: #00ff00 }' })
      const shot = await model.screenshot({ animations: 'disabled' })
      const protrusions = await page.evaluate(async png => {
        const image = new Image()
        image.src = 'data:image/png;base64,' + png
        await image.decode()
        const canvas = document.createElement('canvas')
        canvas.width = image.width
        canvas.height = image.height
        const ctx = canvas.getContext('2d')!
        ctx.drawImage(image, 0, 0)
        const edges = (y: number) => {
          const row = ctx.getImageData(0, Math.round(image.height * y), image.width, 1).data
          let left = Math.round(image.width / 4), right = image.width - left
          while (row[left * 4 + 1] > 170) left++
          while (row[right * 4 + 1] > 170) right--
          return { left, right }
        }
        const body = edges(.51)
        return [.229, .323, .418].map(y => body.left - edges(y).left).concat(edges(.37).right - body.right)
      }, shot.toString('base64'))
      for (const pixels of protrusions) {
        expect(pixels).toBeGreaterThanOrEqual(2)
        expect(pixels).toBeLessThanOrEqual(7)
      }
    })
  }
})

test('Свет на металле движется вместе со сценой и возвращается при обратном скролле', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  const scene = page.locator('.scene')
  const medals = scene.locator('.medal')
  await expect(medals).toHaveCount(6)
  const masks = await medals.evaluateAll(async items => Promise.all(items.map(async el => {
    const mask = getComputedStyle(el.querySelector('.reflection')!).maskImage
    const texture = new Image()
    texture.src = mask.slice(5, -2)
    await texture.decode()
    return [texture.naturalWidth, texture.naturalHeight, getComputedStyle(el.querySelector('img')!).filter]
  })))
  for (const [w, h, filter] of masks) {
    expect([w, h]).toEqual([320, 320])
    expect(filter).toBe('none')
  }
  const position = (progress: number) => scene.evaluate(async (el, progress) => {
    const range = el.querySelector('.model')!.clientHeight * .97
    const top = Math.ceil(progress * range)
    window.scrollTo({ top, behavior: 'instant' })
    const deadline = performance.now() + 2500
    const target = Math.min(1, top / range)
    while (Math.abs(Number((el as HTMLElement).style.getPropertyValue('--in')) - target) > .0001) {
      if (performance.now() > deadline) throw new Error('Прокрутка не завершилась')
      await new Promise(resolve => requestAnimationFrame(resolve))
    }
    return Array.from(el.querySelectorAll('.reflection'), item =>
      new DOMMatrix(getComputedStyle(item, '::before').transform).m41)
  }, progress)
  const darkReflection = (selector: string) => scene.locator(selector + ' .reflection').evaluate(el =>
    new DOMMatrix(getComputedStyle(el, '::after').transform).m42 / el.getBoundingClientRect().width)
  const first = await position(0)
  const clear = await darkReflection('.low')
  expect(clear).toBeGreaterThan(.9)
  const middle = await position(.5)
  const end = await position(1)
  expect(await darkReflection('.low')).toBeLessThan(.1)
  expect(await darkReflection('.top')).toBeGreaterThan(.65)
  for (let i = 0; i < first.length; i++) {
    expect(Math.abs(first[i] - end[i])).toBeGreaterThan(30)
    expect(middle[i]).toBeGreaterThan(Math.min(first[i], end[i]))
    expect(middle[i]).toBeLessThan(Math.max(first[i], end[i]))
  }
  expect(await position(.5)).toEqual(middle)
  expect(await position(0)).toEqual(first)
  expect(await darkReflection('.low')).toBeCloseTo(clear, 2)
  await page.setViewportSize({ width: 390, height: 844 })
  await expect.poll(() => darkReflection('.low')).toBeGreaterThan(.9)
  await position(1)
  expect(await darkReflection('.low')).toBeLessThan(.1)
  expect(await darkReflection('.far')).toBeLessThan(.1)
  expect(await darkReflection('.top')).toBeGreaterThan(.65)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect.poll(() => scene.locator('.objects').first().evaluate(el => el.getAnimations({ subtree: true }).length)).toBe(0)
  await expect(scene.locator('.reflection').first().evaluate(el => getComputedStyle(el, '::before').animationName)).resolves.toBe('none')
})

test('Медальоны остаются по сторонам телефона при плавной прокрутке в обе стороны', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/')
    const scene = page.locator('.scene')
    const frames = await scene.evaluate(async el => {
      await document.fonts.ready
      const model = el.querySelector('.model')!
      await Promise.all(model.getAnimations().map(anim => anim.finished))
      const read = () => Number((el as HTMLElement).style.getPropertyValue('--in'))
      const tick = () => new Promise(resolve => requestAnimationFrame(resolve))
      const box = (name: string) => el.querySelector(name)!.getBoundingClientRect()
      const samples = []
      for (const to of [Math.ceil(model.clientHeight * .97), 0]) {
        scrollTo({ top: to, behavior: 'instant' })
        const deadline = performance.now() + 2000
        const path = []
        do {
          await tick()
          const phone = model.getBoundingClientRect()
          const wave = box('.back')
          const right = box('.edge')
          path.push({
            pose: read(),
            right: (right.x + right.width / 2 - phone.x) / phone.width,
            left: (wave.x + wave.width / 2 - phone.x) / phone.width,
            separated: box('.left').bottom < wave.top && wave.bottom < box('.low').top,
          })
        } while (read() !== (to ? 1 : 0) && performance.now() < deadline)
        samples.push(path)
      }
      return samples
    })
    for (const [direction, path] of frames.entries()) {
      expect(path[path.length - 1].pose).toBe(1 - direction)
      expect(path.some(sample => sample.pose > 0 && sample.pose < 1)).toBe(true)
      expect(path.every((sample, i) => !i || (sample.pose - path[i - 1].pose) * (direction ? -1 : 1) >= 0)).toBe(true)
      if (width > 720) expect(path.every(sample => sample.right > .64)).toBe(true)
      else {
        expect(path.every(sample => sample.left < .18)).toBe(true)
        expect(path.every(sample => sample.separated)).toBe(true)
      }
    }
  }
})

test('Мобильная обложка раскрывает монеты и синхронно меняет шапку', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  const header = page.locator('header')
  const login = header.locator('.login')
  const model = page.locator('.model')
  const sky = page.locator('.sky')
  await expect(sky).toHaveCount(2)
  expect(await sky.evaluateAll(layers => layers.map(el => getComputedStyle(el, '::after').animationDuration)))
    .toEqual(['12s', '12s'])
  const positions = () => model.evaluate(el => {
    const rect = (selector: string) => el.parentElement!.querySelector(selector)!.getBoundingClientRect()
    return ['.left', '.low', '.top', '.far'].map(selector => {
      const { x, width } = rect(selector)
      return x + width / 2
    })
  })
  await model.evaluate(async el => {
    await document.fonts.ready
    await Promise.all(el.getAnimations().map(anim => anim.finished))
    // Freeze idle floating so only the scroll-linked displacement is measured.
    const objects = el.parentElement!.querySelectorAll('.medal')
    await Promise.all(Array.from(objects).flatMap(item => item.getAnimations()).map(anim => {
      anim.pause()
      return anim.ready
    }))
  })
  const start = await positions()
  const height = await model.evaluate(el => el.clientHeight)
  const scroll = (top: number) => page.evaluate(top => window.scrollTo({ top, behavior: 'instant' }), top)
  await scroll(height)
  await expect(model).toHaveClass(/upright/)
  const end = await positions()
  for (let i = 0; i < end.length; i++) {
    expect((end[i] - start[i]) * (i < 2 ? -1 : 1)).toBeGreaterThan(10)
    expect(end[i]).toBeGreaterThan(15)
    expect(end[i]).toBeLessThan(375)
  }
  const phone = page.locator('.phone')
  expect((await phone.boundingBox())!.width).toBeCloseTo(390 * .65, 0)
  await expect(login).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  const origin = await phone.evaluate(el => scrollY + el.getBoundingClientRect().top)
  await scroll(origin + 20)
  await expect(header).toHaveCSS('color', 'rgb(255, 255, 255)')
  await expect(login).toHaveCSS('background-color', 'rgb(46, 100, 237)')
  await scroll(origin + height)
  await expect(header).toHaveCSS('color', 'rgb(255, 255, 255)')
  await expect(login).toHaveCSS('background-color', 'rgb(46, 100, 237)')
  await scroll(0)
  await expect(login).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  await expect.poll(positions).toEqual(start)
})

test('Шаги меняются через 5 секунд после выбора, свайпа или возврата к инструкции', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.clock.install()
  await page.goto('/')
  const steps = page.locator('#steps button')
  const check = async (index: number) => {
    await expect(steps.nth(index)).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('#sample img').nth(index)).toHaveAttribute('aria-hidden', 'false')
  }
  const checkRestart = async (index: number) => {
    await page.clock.fastForward(4200)
    await check(index)
    await page.clock.fastForward(950)
    await check((index + 1) % 3)
  }
  const showSteps = async () => {
    await page.locator('#apps').evaluate(el => el.scrollIntoView({ block: 'start', behavior: 'instant' }))
    await expect(page.locator('#sample')).toBeInViewport({ ratio: .75 })
    await expect(page.locator('#steps')).toBeInViewport({ ratio: .75 })
  }
  await expect(steps.first()).toBeAttached()
  await expect(page.locator('#sample button')).toHaveCount(0)
  await page.clock.fastForward(5500)
  await check(0)
  await showSteps()
  for (const index of [1, 2, 0]) {
    await page.clock.fastForward(5100)
    await check(index)
  }
  await page.clock.fastForward(2600)
  await steps.nth(2).press('Enter')
  await checkRestart(2)
  await page.clock.fastForward(2300)
  await page.locator('.platforms button').first().press('Enter')
  await checkRestart(1)

  await page.clock.fastForward(2400)
  await page.locator('#sample .viewport').evaluate(target => {
    const point = (clientX: number) => new Touch({ identifier: 1, target, clientX, clientY: 200 })
    target.dispatchEvent(new TouchEvent('touchstart', { bubbles: true, touches: [point(280)] }))
    target.dispatchEvent(new TouchEvent('touchend', { bubbles: true, changedTouches: [point(100)] }))
  })
  await checkRestart(0)
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
  await expect(page.locator('#steps')).not.toBeInViewport()
  await page.clock.fastForward(5500)
  await check(1)
  await showSteps()
  await checkRestart(1)

  const setHidden = (hidden: boolean) => page.evaluate(value => {
    if (value) Object.defineProperty(document, 'hidden', { value, configurable: true })
    else Reflect.deleteProperty(document, 'hidden')
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)
  await setHidden(true)
  await page.clock.fastForward(5500)
  await check(2)
  await setHidden(false)
  await checkRestart(2)

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('#sample img.current')).toHaveCSS('transition-property', 'none')
  await page.clock.fastForward(5500)
  await check(0)
  await steps.nth(1).click()
  await page.clock.fastForward(5500)
  await check(1)
})

test('Подарок следует только за близким курсором и замирает при уменьшении движения', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/#subscription')
  const art = page.locator('.trial .art')
  const image = art.locator('img')
  await expect(image).toBeInViewport()
  await art.evaluate(async el => {
    await document.fonts.ready
    await Promise.all(el.parentElement!.getAnimations().map(anim => anim.finished))
  })
  const box = (await art.boundingBox())!
  const y = box.y + box.height * .5
  const x = box.x + box.width * .74
  await page.mouse.move(box.x + box.width + 90, y)
  await expect(image).toHaveCSS('transform', 'none')
  await page.mouse.move(x, y)
  await expect(image).not.toHaveCSS('transform', 'none')
  await page.mouse.move(box.x + box.width + 90, y)
  await expect(image).toHaveCSS('transform', 'none')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.mouse.move(x, y)
  await expect(image).toHaveCSS('transform', 'none')
})
