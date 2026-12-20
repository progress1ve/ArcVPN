import type { Account, BankOrder, Plan, Quote } from './contracts'

export function discountFor(account: Account, plan: Plan, quote?: Quote) {
  const offer = account.first_purchase_discount_offer
  if (!offer?.active || !offer.has_discount) return undefined
  if (quote) {
    return offer.early_schedule && quote.discount_percent === offer.discount_percent
      ? (quote.discount_amount_cents ?? undefined)
      : undefined
  }
  return (
    offer.prices_cents?.[plan.id] ??
    (!offer.early_schedule && offer.tariff_id === plan.id ? offer.final_amount_cents : undefined)
  )
}

export function prepareOrder(
  account: Account,
  plan: Plan,
  restricted: boolean,
  quote?: Quote,
): Extract<BankOrder, { kind: 'subscription' }> {
  const offer = account.first_purchase_discount_offer
  const reminder = account.trial_pre_expiry_offer
  const offerPrice = discountFor(account, plan, quote)
  const price = quote?.price_rub ?? plan.price_rub
  const discount = offer?.active && offerPrice && offer.has_discount ? offer : null
  const stage = restricted && reminder?.eligible && !quote && reminder.tariff_id === plan.id
  const binding = {
    expectedAmountCents: offerPrice ?? price * 100,
    ...(stage ? { offerCode: reminder.offer_code, offerVpnKeyId: reminder.vpn_key_id } : {}),
    ...(discount
      ? {
          discountOfferCode: discount.offer_code,
          discountOfferPercent: discount.discount_percent,
          discountOfferAmountCents: offerPrice,
          discountOfferTariffId: plan.id,
          discountOfferVpnKeyId: discount.vpn_key_id,
        }
      : restricted && offer?.active && !stage
        ? {
            discountOfferTariffId: plan.id,
            discountOfferVpnKeyId: offer.vpn_key_id,
          }
        : {}),
  }
  return {
    kind: 'subscription',
    plan: { ...plan, price_rub: price },
    binding,
    promo: '',
    custom: Boolean(quote),
    devices: quote?.device_limit ?? plan.device_limit,
    lte: quote?.lte_quota_gb ?? plan.lte_quota_gb,
  }
}
