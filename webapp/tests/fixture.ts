import { test as base, expect, type Page } from '@playwright/test'
import { join } from 'node:path'
import type { Account, Catalog, Devices, Message, Notifications, Status } from '../src/cabinet/lib/contracts'

export { expect }
const products = ['economy', 'standard', 'family'] as const
const prices = [
  [93, 259, 499, 931],
  [145, 399, 759, 1469],
  [345, 939, 1789, 3389],
]
export const catalog: Catalog = {
  addons: {
    lte_prices_rub: { 5: 20, 15: 35, 30: 60, 45: 90, 75: 175, 115: 290 },
    device_price_rub: 25,
    max_devices: 15,
  },
  payment_methods: { sbp: true, card: true, crypto: false, cryptobot: false },
  tariffs: products.flatMap((code, i) =>
    [1, 3, 6, 12].map((period, j) => ({
      id: i * 4 + j + 1,
      product_code: code,
      name: code,
      period_months: period,
      duration_days: period * 30,
      price_rub: prices[i][j],
      lte_quota_gb: [0, 45, 115][i],
      lte_cycle_days: 30,
      device_limit: [2, 3, 8][i],
    })),
  ),
}

export function state() {
  const account: Account = {
    telegram_id: 1042456749,
    first_name: 'Алексей',
    registered_on: '2025-11-08',
    username: 'alexey',
    email_available: true,
    email_verified: false,
    identity_source: 'telegram',
    trial_methods: { sbp: true, bank_card: true },
  }
  const status: Status = {
    telegram_id: account.telegram_id,
    keys: [
      {
        is_active: true,
        is_trial: false,
        has_sub: true,
        expires_at_unix: Math.floor(Date.now() / 1000) + 331 * 86400,
        lte_quota_gb: 45,
        lte_used_bytes: 5 * 1024 ** 3,
        lte_remaining_bytes: 40 * 1024 ** 3,
        sub_url: 'https://example.test/connection',
        import_url: 'https://example.test/import',
      },
    ],
  }
  const trialKey = { ...status.keys[0] }
  const devices: Devices = {
    device_limit: 3,
    online_total: 1,
    devices: [
      { id: 1, display_name: 'Мой iPhone', model: 'iPhone 16', platform: 'ios', browser: 'happ' },
      { id: 2, display_name: 'Ноутбук', platform: 'windows', browser: 'incy' },
      { id: 3, display_name: 'Планшет', platform: 'android' },
    ],
    restorable: [
      { id: 4, platform: 'android', display_name: 'Старый телефон', revoked_at: '2026-10-12 13:15:00' },
    ],
  }
  const messages: Message[] = [
    {
      id: 1,
      body: 'Здравствуйте! Чем помочь?',
      created_at: new Date().toISOString(),
      sender: 'admin',
      is_ai: true,
    },
  ]
  return {
    account,
    status,
    trialKey,
    devices,
    messages,
    catalog: structuredClone(catalog),
    unauthorized: false,
    handoff: false,
    enabled: true,
    applied: false,
    payment: 'pending',
    billing: true,
    free: 0,
    sendFails: false,
    allowCardCheckout: false,
    priceChanged: false,
    rejectPreference: false,
    preferences: { expiry: true, traffic: false, connection: true } as Notifications,
    calls: [] as { path: string; method: string; data: Record<string, unknown>; init: boolean }[],
    issues: [] as string[],
    loaded: [] as string[],
  }
}

export const test = base.extend<{ data: ReturnType<typeof state> }>({
  data: [
    async ({ page, baseURL }, use) => {
      const data = state()
      page.on('pageerror', (e) => data.issues.push(e.message))
      page.on('console', (e) => {
        if (e.type() === 'error' && !e.text().includes('Failed to load resource'))
          data.issues.push(e.text().slice(0, 200))
      })
      page.on('response', (r) => {
        const path = new URL(r.url()).pathname
        if (r.status() >= 400 && !path.startsWith('/api/'))
          data.issues.push('HTTP ' + r.status() + ' ' + path)
        if (r.request().resourceType() === 'script') data.loaded.push(path)
      })
      await page.context().route('**/*', async (route) => {
        const req = route.request()
        const url = new URL(req.url())
        const path = url.pathname
        if (url.origin !== new URL(baseURL!).origin) {
          if (url.host === 'example.test' || url.host === 't.me') return route.fulfill({ body: 'OK' })
          if (req.method() !== 'GET') data.issues.push('Unexpected external request')
          return route.abort()
        }
        if (!path.startsWith('/api/')) {
          if (req.method() !== 'GET') {
            data.issues.push('Unexpected mutation')
            return route.abort()
          }
          return route.continue()
        }
        const method = req.method()
        if (path === '/api/payments/card' && !data.allowCardCheckout) data.issues.push('Unexpected card checkout')
        const body = req.postDataJSON() || {}
        data.calls.push({ path, method, data: body, init: Boolean(req.headers()['x-telegram-init-data']) })
        const ok = (payload: object) => route.fulfill({ json: { ok: true, ...payload } })
        const fail = (status: number, error: string) => route.fulfill({ status, json: { ok: false, error } })
        if (path === '/api/public/config')
          return ok({ bot_url: 'https://t.me/example', telegram_trial_days: 1 })
        if (path === '/api/public/tariffs')
          return ok({
            tariffs: data.catalog.tariffs.map((plan) => ({
              ...plan,
              monthly_rub: Math.round(plan.price_rub / plan.period_months),
            })),
          })
        if (path === '/api/auth/email/request') return ok({ sent: true })
        if (path === '/api/auth/email/verify') {
          if (body.code !== '123456') return fail(400, 'invalid_code')
          if (body.purpose !== 'link') {
            data.unauthorized = false
            Object.assign(data.account, {
              identity_source: 'email',
              free_trial_available: true,
              paid_trial_offer: 'available',
              trial_offer: {
                paid_amount_rub: 10,
                paid_days: 7,
                renewal_amount_rub: 145,
                renewal_period_days: 30,
              },
            })
          }
          Object.assign(data.account, { email: body.email, email_verified: true })
          return ok({ email: body.email })
        }
        if (path === '/api/auth/email/unlink') {
          Object.assign(data.account, { email: null, email_verified: false })
          return ok({})
        }
        if (path === '/api/auth/logout') {
          data.unauthorized = true
          return ok({})
        }
        if (path === '/api/public/custom-tariff-quote' || path === '/api/tariffs/custom-quote') {
          const device_limit = Number(url.searchParams.get('device_limit'))
          const lte_quota_gb = Number(url.searchParams.get('lte_quota_gb'))
          const period_months = Number(url.searchParams.get('period_months'))
          const percent = data.account.first_purchase_discount_offer?.discount_percent || 0
          if (lte_quota_gb === 175) await new Promise((resolve) => setTimeout(resolve, 700))
          const price_rub = lte_quota_gb === 500 ? 1737 : lte_quota_gb === 225 ? 850 : 399
          return ok({
            device_limit,
            lte_quota_gb,
            period_months,
            price_rub,
            discount_percent: percent,
            discount_amount_cents: percent ? price_rub * (100 - percent) : null,
          })
        }
        if (data.unauthorized) return fail(401, 'unauthorized')
        if (path === '/api/status') return ok(data.status)
        if (path === '/api/account') return ok(data.account)
        if (path === '/api/tariffs') return ok(data.catalog)
        if (path === '/api/referral')
          return ok({
            enabled: data.enabled,
            site_link: 'https://example.test/invite/alexey',
            link: 'https://t.me/example?start=invite',
            trial_bonus_days: 5,
            purchase_bonus_days: 15,
            total_invited: 4,
            earned_days: 30,
          })
        if (path === '/api/trials/email-free') {
          data.account.free_trial_available = false
          data.status.keys = [
            {
              ...data.trialKey,
              is_trial: true,
              lte_quota_gb: 5,
              lte_used_bytes: 0,
              lte_remaining_bytes: 5 * 1024 ** 3,
              expires_at_unix: Math.floor(Date.now() / 1000) + 86400,
            },
          ]
          data.devices.devices = []
          data.free++
          return ok({ trial_days: 1 })
        }
        if (path === '/api/offers/trial-pre-expiry/event') return ok({ recorded: true })
        if (path === '/api/billing/recurring') {
          if (method === 'DELETE') data.billing = false
          return ok({
            enabled: data.billing,
            provider_ready: true,
            method: data.billing
              ? {
                  display_title: 'Карта Мир',
                  amount_cents: 14500,
                  period_days: 30,
                  next_charge_at: '2027-01-21T18:00:00Z',
                }
              : null,
          })
        }
        if (path === '/api/preferences') {
          if (data.rejectPreference && method === 'POST') return fail(503, 'unavailable')
          Object.assign(data.preferences, body)
          return ok({ notifications: data.preferences })
        }
        if (path === '/api/devices') return ok(data.devices)
        if (path.startsWith('/api/devices/')) {
          const id = Number(path.split('/')[3])
          if (method === 'DELETE') {
            data.devices.restorable!.push({
              ...data.devices.devices.find((d) => d.id === id)!,
              revoked_at: '2026-12-01 13:00:00',
            })
            data.devices.devices = data.devices.devices.filter((d) => d.id !== id)
          }
          if (method === 'PATCH')
            data.devices.devices.find((d) => d.id === id)!.display_name = body.display_name
          if (method === 'POST') {
            const old = data.devices.restorable!.find((d) => d.id === id)!
            if (!body.confirm || old.revoked_at !== body.revoked_at) return fail(409, 'confirmation_required')
            data.devices.devices.push(old)
            data.devices.restorable = data.devices.restorable!.filter((d) => d.id !== id)
          }
          return ok({ display_name: body.display_name })
        }
        if (path === '/api/promocodes/validate') {
          if (!['START10', 'ARCTRIAL20'].includes(body.code)) return fail(400, 'promocode_not_found')
          const amount = body.code === 'START10' ? 360 : 320
          return ok({
            code: body.code,
            base_amount_rub: 399,
            discount_label: body.code === 'ARCTRIAL20' ? '20%' : '10%',
            discount_rub: 399 - amount,
            final_amount_rub: amount,
          })
        }
        if (path.startsWith('/api/payments/') && method === 'POST') {
          if (data.priceChanged) return fail(409, 'price_changed')
          return ok({
            order_id: 'sample',
            status: 'pending',
            confirmation_url: 'https://example.test/pay',
            amount_rub: body.expected_amount_cents / 100,
          })
        }
        if (
          path.startsWith('/api/payments/sbp/') ||
          path.startsWith('/api/payments/crypto/') ||
          path.startsWith('/api/payments/cryptobot/')
        )
          return ok({
            confirmation_url: data.payment === 'pending' ? 'https://example.test/verified' : null,
            status: data.payment === 'review' ? 'succeeded' : data.payment,
            applied: data.applied,
            review_required: data.payment === 'review',
          })
        if (path === '/api/support/manager') {
          data.handoff = true
          return ok({ manager_requested: true, ai: { enabled: true, pending: false, handoff: true } })
        }
        if (path === '/api/support/messages') {
          if (method === 'POST' && data.sendFails) return fail(429, 'try_later')
          const ai = { enabled: true, pending: false, handoff: data.handoff }
          if (method === 'POST') {
            const message: Message = {
              id: data.messages.length + 1,
              created_at: new Date().toISOString(),
              sender: 'user',
              body: body.body,
            }
            data.messages.push(message)
            return ok({ message, ai })
          }
          return ok({
            messages: data.messages.filter((m) => m.id > Number(url.searchParams.get('after'))),
            manager_message_id: data.messages.filter((message) => message.is_ai).at(-1)?.id ?? null,
            manager_requested: data.handoff,
            ai,
          })
        }
        data.issues.push('Unexpected API endpoint ' + path)
        return fail(404, 'unknown')
      })
      await use(data)
      expect(data.issues).toEqual([])
    },
    { auto: true },
  ],
})

export const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
export const tab = (page: Page, name: string) =>
  page.getByRole('navigation', { name: 'Навигация' }).getByRole('button', { name, exact: true })
export const sbpOption = (page: Page) => page.getByRole('button', { name: /^СБП / })
export async function snap(page: Page, name: string) {
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all(
      [...document.querySelectorAll<HTMLImageElement>('.arc-art img')].map((img) => img.decode()),
    )
    await Promise.all(
      document
        .getAnimations()
        .filter((a) => a.effect?.getTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => {})),
    )
  })
  const metrics = await page.evaluate(() => ({
    pageOverflow: document.documentElement.scrollWidth > innerWidth,
    cropped: [
      ...document.querySelectorAll<HTMLElement>(
        '.arc button, .arc h1, .arc h2, .arc strong, .arc p, .arc small, .arc dialog',
      ),
    ]
      .filter(
        (el) => el.clientWidth && el.scrollWidth > el.clientWidth + 2 && !el.classList.contains('arc-link'),
      )
      .map((el) => el.className),
  }))
  expect(metrics, name).toEqual({ pageOverflow: false, cropped: [] })
  const out = process.env.ARC_SCREEN_DIR
  if (out)
    await page.screenshot({
      path: join(out, name + '-' + page.viewportSize()!.width + '.png'),
      animations: 'disabled',
    })
}

export async function telegram(page: Page, photo?: string) {
  await page.addInitScript((photo) => {
    let handler: (() => void) | null = null
    const events: Record<string, () => void> = {}
    const calls: string[] = []
    const app = {
      initData: 'fixture',
      initDataUnsafe: {
        user: { first_name: 'Алексей', last_name: 'Иванов', username: 'alexey', photo_url: photo },
      },
      safeAreaInset: { top: 24, bottom: 13, left: 3, right: 4 },
      contentSafeAreaInset: { top: 36, bottom: 2, left: 1, right: 1 },
      ready() {},
      expand() {},
      setHeaderColor() {},
      setBackgroundColor() {},
      setBottomBarColor() {},
      onEvent(key: string, fn: () => void) {
        events[key] = fn
      },
      openLink(url: string) {
        calls.push(url)
      },
      HapticFeedback: {
        selectionChanged() {
          calls.push('select')
        },
        impactOccurred() {},
        notificationOccurred() {},
      },
      BackButton: {
        onClick(fn: () => void) {
          handler = fn
        },
        offClick() {
          handler = null
        },
        show() {},
        hide() {},
      },
    }
    Object.assign(window, {
      Telegram: { WebApp: app },
      pressBack: () => handler?.(),
      tgEvents: events,
      tgCalls: calls,
    })
  }, photo)
}
