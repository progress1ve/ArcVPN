export type Tab = 'home' | 'friends' | 'support' | 'profile'
export type Page =
  | 'tariffs'
  | 'custom-tariff'
  | 'addons'
  | 'connect'
  | 'chat'
  | 'devices'
  | 'notifications'
  | 'billing'
  | 'email'
  | 'agreement'
export type Product = 'economy' | 'standard' | 'family'
export type Method = 'sbp' | 'card' | 'crypto' | 'cryptobot'
export type CheckoutMethod = 'sbp' | 'crypto' | 'cryptobot'
export type Kind = 'subscription' | 'addon' | 'trial'

export interface Access {
  is_active: boolean
  is_trial: boolean
  expires_at_unix: number
  lte_quota_gb: number
  lte_used_bytes: number
  lte_remaining_bytes?: number
  lte_cycle_reset_at?: string | null
  has_sub: boolean
  sub_url?: string | null
  import_url?: string | null
}

export interface Status {
  telegram_id: number
  keys: Access[]
  links?: { support_url?: string }
}

export interface Plan {
  id: number
  period_months: number
  duration_days: number
  product_code: Product
  price_rub: number
  device_limit: number
  lte_quota_gb: number
  lte_cycle_days: number
}

export interface Catalog {
  usd_rub_kopecks?: number | null
  tariffs: Plan[]
  payment_methods: { sbp: boolean; card: boolean; crypto?: boolean; cryptobot?: boolean }
  addons: { lte_prices_rub: Record<number, number>; device_price_rub: number; max_devices: number }
}

export interface Quote {
  period_months: number
  device_limit: number
  lte_quota_gb: number
  price_rub: number
  discount_amount_cents?: number | null
  discount_percent?: number
}

export interface Promo {
  code: string
  base_amount_rub: number
  final_amount_rub: number
  discount_label: string
  discount_rub: number
}

export type Trial = {
  paid_days: number
  paid_amount_rub: number
  renewal_period_days: number
  renewal_amount_rub: number | null
}

export type Discount = {
  active: boolean
  has_discount: boolean
  early_schedule?: boolean
  offer_code: string
  discount_percent: number
  expires_at_utc?: string
  expires_at_unix?: number
  tariff_id?: number
  vpn_key_id?: number
  subtext?: string
  final_amount_cents?: number
  prices_cents?: Record<number, number>
  claimed_order_id?: string | null
  claimed_tariff_id?: number
  claimed_is_custom?: boolean
  claimed_devices?: number
  claimed_lte_gb?: number
}

export interface Account {
  telegram_id: number
  username?: string
  first_name?: string
  registered_on?: string | null
  email?: string | null
  email_verified: boolean
  email_available: boolean
  identity_source?: 'email' | 'telegram'
  free_trial_available?: boolean
  paid_trial_offer?: string
  trial_offer?: Trial
  trial_methods?: { sbp: boolean; bank_card: boolean }
  trial_pre_expiry_offer?: {
    eligible: boolean
    tariff_id: number
    vpn_key_id: number
    offer_code: string
    price_rub?: number
    subtext?: string
  } | null
  first_purchase_discount_offer?: Discount | null
}

export interface Device {
  id: number
  platform: string
  browser?: string
  display_name?: string
  model?: string
  screen_size?: string
  revoked_at?: string
}

export interface Devices {
  devices: Device[]
  restorable?: Device[]
  device_limit: number
  online_total: number
}

export interface Referral {
  enabled: boolean
  code?: string
  site_link?: string
  telegram_link?: string
  link?: string
  total_invited?: number
  earned_days?: number
  purchase_bonus_days?: number
  trial_bonus_days?: number
}

export type Notifications = Record<'expiry' | 'traffic' | 'connection', boolean>
export interface Billing {
  enabled: boolean
  provider_ready: boolean
  method?: {
    display_title: string
    amount_cents?: number
    period_days?: number
    next_charge_at?: string
  } | null
}

export interface Message {
  id: number
  body: string
  sender: 'admin' | 'user'
  is_ai?: boolean | 0 | 1 | null
  created_at: string
}
export interface Thread {
  messages?: Message[]
  message?: Message
  assistant_message?: Message
  manager_message_id?: number | null
  manager_requested?: boolean
  ai?: { enabled: boolean; pending: boolean; handoff: boolean }
}

export type OfferBinding = {
  offerCode?: string
  offerVpnKeyId?: number
  discountOfferCode?: string
  discountOfferPercent?: number
  discountOfferAmountCents?: number
  discountOfferTariffId?: number
  discountOfferVpnKeyId?: number
  expectedAmountCents: number
}

export interface Invoice {
  order_id: string
  confirmation_url: string
  status: string
  amount_rub: number
  payment_method?: Method
}
export interface PaymentResult {
  status: string
  confirmation_url?: string | null
  applied: boolean
  review_required?: boolean
  fulfillment_status?: string
  offer_code?: string
}

export interface ApiFailure {
  code?: number
  reason?: string
  orderId?: string
}

export type BankOrder =
  | {
      kind: 'subscription'
      plan: Plan
      devices: number
      lte: number
      custom: boolean
      binding: OfferBinding
      promo: string
    }
  | { kind: 'addon'; lte: number; devices: number; amount: number }
  | { kind: 'trial'; trial: Trial }
