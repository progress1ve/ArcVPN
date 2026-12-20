import * as client from '../../lib/api.js'
import type {
  Account,
  BankOrder,
  Billing,
  Catalog,
  Device,
  Devices,
  Invoice,
  Method,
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
  payment: (id: string): Promise<PaymentResult> => client.fetchSbpPayment(id),
  create(order: BankOrder, method: Method, renew: boolean): Promise<Invoice> {
    if (import.meta.env.DEV && order.kind !== 'trial') {
      const cents = order.kind === 'addon' ? order.amount : order.binding.expectedAmountCents
      return Promise.resolve({
        order_id: 'dev-preview',
        confirmation_url: '',
        status: 'pending',
        amount_rub: cents / 100,
      })
    }
    if (order.kind === 'trial') {
      return client.createEmailTrialPayment(
        method === 'card' ? 'bank_card' : 'sbp',
        order.trial.renewal_amount_rub,
      )
    }
    if (order.kind === 'addon')
      return client.createAddonPayment(order.lte, order.devices, method, order.amount)
    const create = method === 'card' ? client.createCardPayment : client.createSbpPayment
    return create(order.plan.id, order.devices, order.lte, order.promo, renew, order.custom, order.binding)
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
