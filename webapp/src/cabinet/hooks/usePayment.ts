import { useCallback, useEffect, useRef, useState } from 'react'
import { haptic, openPayment } from '../../lib/telegram'
import { api } from '../lib/api'
import { forgetParams } from '../lib/intent'
import { readSession, saveSession } from '../lib/format'
import type { ApiFailure, BankOrder, CheckoutMethod, Kind, PaymentResult } from '../lib/contracts'

export const pendingKey = 'arcvpn-pending-payment'
type Pending = {
  orderId: string
  savedAt: number
  confirmationUrl?: string
  kind: Kind
  method?: CheckoutMethod
  addonLteGb?: number
  addonDevices?: number
  owner?: number
}
type Result = 'awaiting' | 'success' | 'review' | 'canceled' | 'expired' | 'missing'
const errors: Record<string, string> = {
  payment_provider_unavailable: 'Банк временно недоступен. Попробуйте позже.',
  recurring_method_not_enabled: 'Автопродление для этого способа недоступно. Проверьте условия.',
  offer_not_available: 'Предложение уже недоступно. Выберите актуальный тариф.',
  offer_temporarily_unavailable: 'Не удалось проверить скидку. Повторите через минуту.',
  payment_reconciliation_pending: 'Банк ещё сверяет прошлый платёж. Повторно платить не нужно.',
  payment_canceled: 'Банк отменил платёж. Вы можете начать заново.',
  trial_terms_changed: 'Стоимость продления изменилась. Подтвердите обновлённые условия.',
  paid_trial_already_used: 'Пробный период уже использован.',
  paid_trial_payment_pending: 'Банк ещё обрабатывает предыдущий платёж.',
  price_changed: 'Стоимость изменилась. Обновили цены, проверьте сумму ещё раз.',
  invalid_addon: 'Проверьте доступные места и пакеты трафика.',
}

function restore(owner: number): Pending | null {
  const saved = readSession<Pending>(pendingKey, 48 * 60 * 60 * 1000)
  const params = new URLSearchParams(location.search)
  const returned = params.get('payment')
  const known = saved && (saved.owner == null || saved.owner === owner)
  if (
    known &&
    (!returned || saved.orderId === returned) &&
    typeof saved.orderId === 'string' &&
    saved.orderId
  ) {
    // Previous Svelte versions stored a redirect. Always re-fetch it from the authenticated endpoint.
    return { ...saved, owner, confirmationUrl: undefined }
  }
  if (saved && !known) saveSession(pendingKey, null)
  if (!returned) return null
  return {
    orderId: returned,
    kind: params.get('screen') === 'addons' ? 'addon' : 'subscription',
    savedAt: Date.now(),
    owner,
  }
}

function terminal(info: PaymentResult): Result {
  if (info.applied) return 'success'
  if (info.review_required || info.fulfillment_status === 'manual_review') return 'review'
  if (info.status === 'canceled' || info.status === 'expired') return info.status
  return 'awaiting'
}

export function validBankLink(url?: string) {
  if (!url) return false
  try {
    const link = new URL(url)
    return link.protocol === 'https:' && !link.username && !link.password
  } catch {
    return false
  }
}

export function usePayment(owner: number, refresh: () => Promise<void>) {
  const [order, setOrder] = useState(() => restore(owner))
  const [state, setState] = useState<Result>('awaiting')
  const [visible, setVisible] = useState(Boolean(order))
  const [checking, setChecking] = useState(false)
  const [unavailable, setUnavailable] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const checkingId = useRef<string | null>(null)
  const active = useRef(true)
  const id = order?.orderId
  const orderMethod: CheckoutMethod = order?.method ?? 'sbp'
  const awaiting = Boolean(id && state === 'awaiting')
  const check = useCallback(async () => {
    if (!id || !awaiting || checkingId.current) return
    checkingId.current = id
    setChecking(true)
    try {
      const result = await api.payment(id, orderMethod)
      if (!active.current || checkingId.current !== id) return
      setUnavailable(false)
      setProcessing(result.status === 'succeeded' || result.status === 'waiting_for_capture')
      setOrder(
        (current) =>
          current && {
            ...current,
            kind: result.offer_code === 'email_paid_trial' ? 'trial' : current.kind,
            confirmationUrl:
              result.status === 'pending' ? (result.confirmation_url ?? current.confirmationUrl) : undefined,
          },
      )
      const next = terminal(result)
      if (next === 'awaiting') return
      setState(next)
      setVisible(true)
      saveSession(pendingKey, null)
      forgetParams('payment')
      haptic(next === 'success' ? 'success' : 'warning')
      await refresh()
    } catch (e) {
      if (!active.current) return
      const code = (e as ApiFailure).code
      if (code === 404 || code === 403) {
        setState('missing')
        saveSession(pendingKey, null)
        forgetParams('payment')
      } else if (code === 401) {
        await refresh()
      } else setUnavailable(true)
    } finally {
      if (checkingId.current === id) checkingId.current = null
      if (active.current) setChecking(false)
    }
  }, [awaiting, id, orderMethod, refresh])

  useEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])

  useEffect(() => {
    if (!awaiting) return
    const resume = () => {
      if (!document.hidden) void check()
    }
    resume()
    const timer = setInterval(resume, 4000)
    window.addEventListener('focus', resume)
    window.addEventListener('pageshow', resume)
    document.addEventListener('visibilitychange', resume)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', resume)
      window.removeEventListener('pageshow', resume)
      document.removeEventListener('visibilitychange', resume)
    }
  }, [check, awaiting])

  async function pay(data: BankOrder, renew: boolean, method: CheckoutMethod = 'sbp') {
    if (lock.current || awaiting) return 'Уже есть незавершённый платёж.'
    lock.current = true
    setBusy(true)
    try {
      const result = await api.create(data, (method === 'sbp' || method === 'card') && renew, method)
      if (!result.order_id) return 'Платёжный сервис не вернул данные платежа.'
      const pending: Pending = {
        owner,
        orderId: result.order_id,
        kind: data.kind,
        method,
        savedAt: Date.now(),
        ...(data.kind === 'addon' ? { addonLteGb: data.lte, addonDevices: data.devices } : {}),
      }
      saveSession(pendingKey, pending)
      setState('awaiting')
      setUnavailable(false)
      setProcessing(result.status === 'succeeded' || result.status === 'waiting_for_capture')
      const confirmationUrl = result.status === 'pending' ? result.confirmation_url : undefined
      setOrder({ ...pending, confirmationUrl })
      setVisible(true)
      if (validBankLink(confirmationUrl)) {
        try {
          openPayment(confirmationUrl)
        } catch {
          setUnavailable(true)
        }
      }
      return ''
    } catch (e) {
      const { reason, orderId } = e as ApiFailure
      if (reason === 'payment_reconciliation_pending' && orderId) {
        const pending: Pending = { owner, orderId, kind: data.kind, method, savedAt: Date.now() }
        saveSession(pendingKey, pending)
        setOrder(pending)
        setProcessing(true)
        setUnavailable(false)
        setState('awaiting')
        setVisible(true)
        return ''
      }
      if (
        [
          'price_changed',
          'offer_not_available',
          'trial_terms_changed',
          'paid_trial_not_eligible',
          'paid_trial_already_used',
          'recurring_method_not_enabled',
        ].includes(reason || '')
      ) {
        await refresh()
      }
      return errors[reason || ''] || 'Не удалось создать платёж. Проверьте подключение и повторите.'
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  return {
    order,
    state,
    awaiting,
    busy,
    visible,
    checking,
    unavailable,
    processing,
    check,
    pay,
    show: () => setVisible(true),
    hide: () => {
      setVisible(false)
      if (!awaiting) setOrder(null)
    },
    reopen: () => {
      if (validBankLink(order?.confirmationUrl)) openPayment(order?.confirmationUrl)
      void check()
    },
  }
}
