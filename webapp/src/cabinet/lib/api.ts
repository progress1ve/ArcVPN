import * as client from '../../lib/api.js'
import type {
  Account,
  BankOrder,
  Billing,
  Catalog,
  CheckoutMethod,
  Device,
  Devices,
  Invoice,
  Notifications,
  PaymentResult,
  Promo,
  Quote,
  Referral,
  Status,
  Thread,
} from './contracts'

// The Svelte landing and the cabinet share the cookie + Telegram initData transport.
export const api = {
  status: (): Promise<Status> => client.fetchStatus(),
  account: (): Promise<Account> => client.fetchAccount(),
  catalog: (): Promise<Catalog> => client.fetchTariffs(),
  devices: (): Promise<Devices> => client.fetchDevices(),
  referral: (): Promise<Referral> => client.fetchReferral(),
  billing: (): Promise<Billing> => client.fetchRecurringPayment(),
  preferences: (): Promise<{ notifications: Notifications }> => client.fetchPreferences(),
  config: (): Promise<{ bot_url: string }> => client.fetchPublicConfig(),
  quote: (months: number, devices: number, lte: number, personal: boolean): Promise<Quote> =>
    client.fetchCustomQuote(months, devices, lte, personal),
  promo: (
    id: number,
    code: string,
    devices: number,
    lte: number,
    custom: boolean,
    base: number,
  ): Promise<Promo> => client.validatePromocode(id, code, devices, lte, custom, base),
  payment: (id: string, method: CheckoutMethod = 'sbp'): Promise<PaymentResult> =>
    client.fetchPaymentStatus(id, method),
  create(order: BankOrder, renew: boolean, method: CheckoutMethod = 'sbp'): Promise<Invoice> {
    if (import.meta.env.DEV && order.kind !== 'trial') {
      const cents = order.kind === 'addon' ? order.amount : order.binding.expectedAmountCents
      return Promise.resolve({
        order_id: 'dev-preview',
        confirmation_url: '',
        status: 'pending',
        amount_rub: cents / 100,
        payment_method: method,
      })
    }
    if (order.kind === 'trial') {
      if (!renew || (method !== 'card' && method !== 'sbp')) throw new Error('trial_consent_required')
      return client.createEmailTrialPayment(method === 'card' ? 'bank_card' : 'sbp', order.trial.renewal_amount_rub)
    }
    if (order.kind === 'addon')
      return client.createAddonPayment(order.lte, order.devices, method, order.amount)
    if (method === 'crypto') {
      return client.createCryptoPayment(
        order.plan.id,
        order.devices,
        order.lte,
        order.promo,
        order.custom,
        order.binding,
      )
    }
    if (method === 'cryptobot') {
      return client.createCryptoBotPayment(
        order.plan.id,
        order.devices,
        order.lte,
        order.promo,
        order.custom,
        order.binding,
      )
    }
    const createBankPayment = method === 'card' ? client.createCardPayment : client.createSbpPayment
    return createBankPayment(
      order.plan.id,
      order.devices,
      order.lte,
      order.promo,
      renew,
      order.custom,
      order.binding,
    )
  },
  restore: (device: Device) => client.restoreDevice(device),
  rename: client.renameDevice,
  release: client.releaseDevice,
  notify: (patch: Partial<Notifications>): Promise<{ notifications: Notifications }> =>
    client.savePreferences(patch),
  history: (after: number): Promise<Thread> => client.fetchSupportMessages(after),
  send: (body: string): Promise<Thread> => client.sendSupportMessage(body),
  manager: (id: number): Promise<Thread> => client.requestSupportManager(id),
  track: client.trackTrialPreExpiryEvent,
  request: client.requestEmailCode,
  verify: client.verifyEmailCode,
  unlink: client.unlinkEmail,
  logout: client.logout,
  disableRenewal: client.disableRecurringPayment,
  freeTrial: client.startEmailFreeTrial,
}
