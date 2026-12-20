import type { Page, Product, Tab } from './contracts'
import { products, terms } from './format'

export type Entry = ReturnType<typeof readEntry>
export function readEntry(url = new URL(location.href)) {
  const params = url.searchParams
  const screen = params.get('screen') || (url.hash === '#connect' ? 'connect' : '')
  const product = params.get('product') as Product
  const months = Number(params.get('months'))
  const from = params.get('offer_entry') || ''
  const winback = params.get('offer') === 'trial_winback'
  const expected =
    (
      {
        first_purchase_discount_10: 10,
        first_purchase_discount_10_reminder: 10,
        first_purchase_discount_15: 15,
        first_purchase_discount_20: 20,
      } as Record<string, number>
    )[from] || 0
  const isOffer = from === 'trial_pre_expiry_tg' || from === 'trial_first_purchase' || Boolean(expected)
  let tab: Tab = 'home'
  const stack: Page[] = []
  if (screen === 'connect' || screen === 'addons') stack.push(screen)
  else if (['billing', 'devices', 'email'].includes(screen)) {
    tab = 'profile'
    stack.push(screen as Page)
  } else if (screen === 'custom-tariff') stack.push('tariffs', 'custom-tariff')
  else if (screen === 'tariffs' || isOffer || winback) stack.push('tariffs')
  return {
    stack,
    tab,
    from,
    expected,
    winback,
    isOffer,
    addDevice: params.get('addon') === 'devices',
    product: winback
      ? ('standard' as const)
      : Object.prototype.hasOwnProperty.call(products, product)
        ? product
        : ('standard' as const),
    months: winback ? 3 : terms.includes(months) ? months : 3,
    devices: Math.max(1, Math.min(15, Math.trunc(Number(params.get('devices'))) || 3)),
    lte: params.has('lte') ? Number(params.get('lte')) : 45,
  }
}

export function forgetParams(...names: string[]) {
  const url = new URL(location.href)
  names.forEach((name) => url.searchParams.delete(name))
  history.replaceState(history.state, '', url.pathname + url.search + url.hash)
}
