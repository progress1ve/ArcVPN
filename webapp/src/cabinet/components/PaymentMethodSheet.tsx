import { useState } from 'react'
import { CaretRight, PromoTag } from './Icons'
import { haptic, selectionHaptic } from '../../lib/telegram'
import { useCabinet } from '../hooks/useCabinet'
import type { ApiFailure, BankOrder, CheckoutMethod, Promo } from '../lib/contracts'
import { api } from '../lib/api'
import { dayLabel, money, monthLabel, products } from '../lib/format'
import { Button, Legal, Metric, Problem } from './Controls'
import { Sheet } from './Sheet'
import { PaymentArtwork, PaymentSticker, SbpMark } from './PaymentSticker'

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
  const recurring = account?.trial_methods?.sbp === true
  const sbpAvailable = catalog?.payment_methods?.sbp === true && (!trial || recurring)
  const cardRecurring = account?.trial_methods?.bank_card === true
  const cardAvailable = catalog?.payment_methods?.card === true && (!trial || cardRecurring)
  const cryptoAvailable = !trial && catalog?.payment_methods?.crypto === true
  const cryptobotAvailable = !trial && catalog?.payment_methods?.cryptobot === true
  const availability = { sbp: sbpAvailable, card: cardAvailable, crypto: cryptoAvailable, cryptobot: cryptobotAvailable }
  const available = Object.values(availability).some(Boolean)
  const [picked, setPicked] = useState<CheckoutMethod | null>(null)
  const [renew, setRenew] = useState(false)
  const [error, setError] = useState('')
  const [promo, setPromo] = useState(initialPromo)
  const [promoBusy, setPromoBusy] = useState(false)
  const [code, setCode] = useState(initialPromo?.code || '')
  const [promoError, setPromoError] = useState('')
  const selectedMethod = picked && availability[picked] ? picked : null
  const confirmation = Boolean(selectedMethod)
  const choose = (next: CheckoutMethod | null) => {
    if (payment.busy) return
    setRenew(false)
    setError('')
    setPicked(next)
    selectionHaptic()
  }
  const canRenew = Boolean(
    ((selectedMethod === 'sbp' && recurring) || (selectedMethod === 'card' && cardRecurring))
    && (trial || (subscription && promo?.code !== 'ARCTRIAL20')),
  )
  const base = trial
    ? order.trial.paid_amount_rub * 100
    : subscription
      ? order.binding.expectedAmountCents
      : order.amount
  const amount = promo ? Math.round(promo.final_amount_rub * 100) : base
  const rate = catalog?.usd_rub_kopecks
  const dollars =
    (selectedMethod === 'crypto' || selectedMethod === 'cryptobot') && rate && rate > 0
      ? (amount / rate).toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : null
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
    if (locked || !selectedMethod || !amount || invalid || (trial && !renew)) return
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
    const issue = await payment.pay(selected, canRenew && renew, selectedMethod)
    if (issue) setError(issue)
    else close()
  }
  const heading = selectedMethod ? {
    sbp: 'Оплата по СБП',
    card: 'Оплата картой',
    crypto: 'Оплата Crypto',
    cryptobot: 'Оплата CryptoBot',
  }[selectedMethod] : 'Способ оплаты'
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
      back={confirmation ? () => choose(null) : undefined}
      busy={payment.busy}
      className="payment-sheet"
    >
      <div key={selectedMethod ?? 'methods'} className="payment-summary">
        <PaymentSticker confirmation={confirmation} method={selectedMethod} />
        <strong key={amount} aria-live="polite">
          <span>
            <Metric value={money(amount)} />
          </span>
          {dollars && <span className="usd-estimate">≈ ${dollars}</span>}
        </strong>
        <p>{description}</p>
      </div>
      {trial && (
        <div className="trial-intro">
          <p>До 3 устройств, 5 ГБ трафика обхода. Основной трафик безлимитный.</p>
        </div>
      )}
      {!confirmation && available && (
        <div className="method-options">
          {sbpAvailable && (
            <button
              type="button"
              className="method-option"
              disabled={locked || invalid}
              onClick={() => choose('sbp')}
            >
              <SbpMark />
              <span className="row-label">
                <strong>СБП</strong>
                <small>Через приложение банка</small>
              </span>
              <CaretRight width={19} height={19} />
            </button>
          )}
          {cardAvailable && (
            <button type="button" className="method-option" disabled={locked || invalid} onClick={() => choose('card')}>
              <span className="payment-mark" aria-hidden="true">
                <PaymentArtwork method="card" size={42} />
              </span>
              <span className="row-label">
                <strong>Банковская карта</strong>
                <small>По номеру карты</small>
              </span>
              <CaretRight width={19} height={19} />
            </button>
          )}
          {cryptoAvailable && (
            <button
              type="button"
              className="method-option"
              disabled={locked || invalid}
              onClick={() => choose('crypto')}
            >
              <span className="payment-mark" aria-hidden="true">
                <PaymentArtwork method="crypto" size={42} />
              </span>
              <span className="row-label">
                <strong>Crypto</strong>
                <small>USDT и другие монеты</small>
              </span>
              <CaretRight width={19} height={19} />
            </button>
          )}
          {cryptobotAvailable && (
            <button
              type="button"
              className="method-option"
              disabled={locked || invalid}
              onClick={() => choose('cryptobot')}
            >
              <span className="payment-mark" aria-hidden="true">
                <PaymentArtwork method="cryptobot" size={42} />
              </span>
              <span className="row-label">
                <strong>CryptoBot</strong>
                <small>Оплата криптовалютой</small>
              </span>
              <CaretRight width={19} height={19} />
            </button>
          )}
        </div>
      )}
      {!available && <Problem>Оплата сейчас недоступна. Попробуйте позже.</Problem>}
      {available && subscription && (
        <>
          <form
            className="promo-entry"
            onSubmit={(e) => {
              e.preventDefault()
              void applyPromo()
            }}
          >
            <PromoTag width={22} height={22} />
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
                  ? selectedMethod === 'card' ? 'Карта сохранится. ' : 'Счёт СБП сохранится. '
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
      {confirmation && (
        <Button
          className="pay-now"
          onClick={submit}
          disabled={
            locked ||
            invalid ||
            !amount ||
            !confirmation ||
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
