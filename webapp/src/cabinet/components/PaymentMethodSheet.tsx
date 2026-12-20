import { useState } from 'react'
import { CaretRight, CreditCard, Money, Ticket } from '@phosphor-icons/react'
import { haptic, selectionHaptic } from '../../lib/telegram'
import { useCabinet } from '../hooks/useCabinet'
import type { ApiFailure, BankOrder, Method, Promo } from '../lib/contracts'
import { api } from '../lib/api'
import { dayLabel, money, monthLabel, products } from '../lib/format'
import { Button, Legal, Metric, Problem } from './Controls'
import { Sheet } from './Sheet'

const methods = [
  { id: 'sbp', title: 'СБП', subtitle: 'Через приложение банка' },
  { id: 'card', title: 'Банковская карта', subtitle: 'Мир, Visa и Mastercard' },
] as const

function PaymentMark({ method }: { method?: Method }) {
  return (
    <span className={'payment-mark mark-' + (method || 'money')} aria-hidden="true">
      {!method ? (
        <span className="banknotes">
          <Money weight="fill" size={76} />
          <Money weight="fill" size={76} />
          <Money weight="fill" size={76} />
        </span>
      ) : method === 'sbp' ? (
        <img src={import.meta.env.BASE_URL + 'assets/payments/sbp.svg'} width="34" height="42" alt="" />
      ) : (
        <span className="card-art">
          <CreditCard weight="fill" size={35} />
          <CreditCard weight="fill" size={39} />
        </span>
      )}
    </span>
  )
}

const promoErrors: Record<string, string> = {
  promocode_not_found: 'Промокод не найден.',
  promocode_disabled: 'Промокод отключён.',
  promocode_expired: 'Срок действия промокода истёк.',
  promocode_exhausted: 'Промокод исчерпан.',
  promocode_already_used: 'Вы уже использовали этот промокод.',
  offer_not_available: 'Скидка больше недоступна.',
}

type Props = {
  order: BankOrder
  close: () => void
  initialPromo?: Promo
  onRemovePromo?: () => void
  invalid?: boolean
}
export function PaymentMethodSheet({ order, close, initialPromo, onRemovePromo, invalid = false }: Props) {
  const {
    session: { account, catalog },
    payment,
  } = useCabinet()
  const subscription = order.kind === 'subscription'
  const trial = order.kind === 'trial'
  const available = methods.filter(({ id }) => catalog?.payment_methods?.[id] === true)
  const supports = (id: Method) => Boolean(account?.trial_methods?.[id === 'card' ? 'bank_card' : 'sbp'])
  const choices = trial ? available.filter(({ id }) => supports(id)) : available
  const [picked, setPicked] = useState<Method>()
  const [renew, setRenew] = useState(false)
  const [error, setError] = useState('')
  const [promo, setPromo] = useState(initialPromo)
  const [promoBusy, setPromoBusy] = useState(false)
  const [code, setCode] = useState(initialPromo?.code || '')
  const [promoError, setPromoError] = useState('')
  const method = choices.find((m) => m.id === picked)?.id
  const choose = (next?: Method) => {
    if (payment.busy) return
    setRenew(false)
    setError('')
    setPicked(next)
    selectionHaptic()
  }
  const canRenew = Boolean(
    method && supports(method) && (trial || (subscription && promo?.code !== 'ARCTRIAL20')),
  )
  const base = trial
    ? order.trial.paid_amount_rub * 100
    : subscription
      ? order.binding.expectedAmountCents
      : order.amount
  const amount = promo ? Math.round(promo.final_amount_rub * 100) : base
  const signature = JSON.stringify(order)
  const [confirmed, setConfirmed] = useState(signature)
  const changed = signature !== confirmed || invalid
  const locked = payment.busy || promoBusy

  async function applyPromo() {
    if (!subscription || !code.trim() || locked) return
    setPromoBusy(true)
    setPromoError('')
    setError('')
    try {
      const offer = await api.promo(
        order.plan.id,
        code.trim(),
        order.devices,
        order.lte,
        order.custom,
        order.plan.price_rub,
      )
      setPromo(offer)
      setCode(offer.code)
      if (offer.code === 'ARCTRIAL20') setRenew(false)
      haptic('success')
    } catch (e) {
      setPromoError(promoErrors[(e as ApiFailure).reason || ''] || 'Промокод не удалось применить.')
      haptic('warning')
    } finally {
      setPromoBusy(false)
    }
  }

  async function submit() {
    if (locked || !method || !amount || invalid || (trial && !renew)) return
    if (changed) {
      setPromo(undefined)
      setRenew(false)
      setConfirmed(signature)
      setError('Проверьте новую сумму и подтвердите оплату ещё раз.')
      return
    }
    const selected =
      subscription && promo
        ? {
            ...order,
            promo: promo.code,
            binding: {
              offerCode: order.binding.offerCode,
              offerVpnKeyId: order.binding.offerVpnKeyId,
              expectedAmountCents: amount,
            },
          }
        : order
    const issue = await payment.pay(selected, method, canRenew && renew)
    if (issue) setError(issue)
    else close()
  }
  const heading = method === 'card' ? 'Оплата картой' : method === 'sbp' ? 'Оплата по СБП' : 'Способ оплаты'
  const description = subscription
    ? (order.custom ? 'Свой тариф' : products[order.plan.product_code]) +
      ' · ' +
      monthLabel(order.plan.period_months)
    : trial
      ? 'Стандарт · ' + dayLabel(order.trial.paid_days)
      : 'Докупка к подписке'
  return (
    <Sheet
      title={heading}
      close={close}
      back={method ? () => choose() : undefined}
      busy={payment.busy}
      className="payment-sheet"
    >
      <div key={method || 'methods'} className="payment-summary">
        <div className="payment-emblem">
          <PaymentMark method={method} />
          <span className="payment-sparks" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
            <i />
            <i />
          </span>
        </div>
        <strong key={amount} aria-live="polite">
          <Metric value={money(amount)} />
        </strong>
        <p>{description}</p>
      </div>
      {trial && (
        <div className="trial-intro">
          <p>До 3 устройств, 5 ГБ трафика обхода. Основной трафик безлимитный.</p>
        </div>
      )}
      {!method && (
        <div role="group" aria-label="Способы оплаты" className="method-options">
          {choices.map(({ id, title, subtitle }) => (
            <button
              key={id}
              type="button"
              className="method-option"
              disabled={locked || invalid}
              onClick={() => choose(id)}
            >
              <PaymentMark method={id} />
              <span className="row-label">
                <strong>{title}</strong>
                <small>{subtitle}</small>
              </span>
              <CaretRight size={17} />
            </button>
          ))}
        </div>
      )}
      {!choices.length && <Problem>Сейчас нет доступных способов оплаты. Попробуйте позже.</Problem>}
      {subscription && (
        <>
          <form
            className="promo-entry"
            onSubmit={(e) => {
              e.preventDefault()
              void applyPromo()
            }}
          >
            <Ticket size={22} />
            <input
              aria-label="Промокод"
              placeholder="Промокод"
              disabled={locked || Boolean(promo)}
              value={code}
              maxLength={64}
              autoCapitalize="characters"
              onChange={(e) => {
                setCode(e.target.value)
                setPromoError('')
              }}
            />
            {promo ? (
              <button
                type="button"
                disabled={locked}
                onClick={() => {
                  if (initialPromo) onRemovePromo?.()
                  setPromo(undefined)
                  setCode('')
                  setError('')
                }}
              >
                Убрать
              </button>
            ) : (
              <button disabled={locked || !code.trim()}>{promoBusy ? 'Проверяем…' : 'Применить'}</button>
            )}
          </form>
          {promoError && <p role="alert">{promoError}</p>}
          {promo && (
            <p role="status" className="success">
              Скидка по промокоду · −{money(promo.discount_rub * 100)}
            </p>
          )}
          {!promo && order.binding.discountOfferPercent && (
            <p role="status">Учтена скидка {order.binding.discountOfferPercent}% на первую покупку</p>
          )}
        </>
      )}
      {canRenew && (
        <button
          className="renew-row"
          type="button"
          role="switch"
          aria-checked={renew}
          disabled={payment.busy}
          onClick={() => {
            setRenew(!renew)
            selectionHaptic()
          }}
        >
          <span className="row-label">
            <strong>{trial ? 'Согласен на автопродление' : 'Автопродление'}</strong>
            <small>
              {trial
                ? 'После пробного периода — ' +
                  money(Number(order.trial.renewal_amount_rub) * 100) +
                  ' за ' +
                  dayLabel(order.trial.renewal_period_days) +
                  '. '
                : renew
                  ? method === 'sbp'
                    ? 'Счёт СБП сохранится. '
                    : 'Карта сохранится. '
                  : 'Способ оплаты не сохраняется. '}
              {(renew || trial) && 'Отключить можно в профиле.'}
            </small>
          </span>
          <i aria-hidden="true" className="arc-switch" />
        </button>
      )}
      {changed && (
        <Problem>
          {invalid
            ? 'Условия изменились. Закройте окно и обновите тариф.'
            : 'Условия изменились. Проверьте сумму.'}
        </Problem>
      )}
      {error && <Problem>{error}</Problem>}
      {method && (
        <Button
          className="pay-now"
          onClick={submit}
          disabled={
            locked ||
            invalid ||
            !amount ||
            !method ||
            (trial && !renew) ||
            (subscription && !promo && Boolean(code.trim()) && !changed)
          }
        >
          {payment.busy ? 'Создаём платёж…' : changed ? 'Проверить условия' : 'Оплатить · ' + money(amount)}
        </Button>
      )}
      <Legal payment />
    </Sheet>
  )
}
