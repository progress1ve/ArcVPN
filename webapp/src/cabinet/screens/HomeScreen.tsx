import { useEffect, useRef } from 'react'
import { ArrowRight, CaretRight, Devices, Signal, Wallet, Power } from '../components/Icons'
import { daysWord } from '../../lib/format'
import { useCabinet } from '../hooks/useCabinet'
import { api } from '../lib/api'
import { Metric, Brand, Button, Problem } from '../components/Controls'
import { Illustration } from '../components/Illustrations'
import { dayLabel, money } from '../lib/format'

export function HomeScreen({ showTrial }: { showTrial?: () => void }) {
  const { session, nav, payment } = useCabinet()
  const { devices, access, account, catalog } = session
  const { days, date } = access
  const reminder = account?.trial_pre_expiry_offer
  const discount = account?.first_purchase_discount_offer
  const plan = catalog?.tariffs.find((p) => p.product_code === 'standard' && p.period_months === 1)
  const amount = discount?.has_discount && plan ? discount.prices_cents?.[plan.id] : undefined
  const hasOffer = discount?.active || reminder?.eligible
  const trial = account?.trial_offer
  const shown = useRef(false)
  useEffect(() => {
    if (reminder?.eligible && !shown.current) {
      shown.current = true
      void api.track('shown')
    }
  }, [reminder?.eligible])

  function showOffer() {
    if (reminder?.eligible && !discount?.early_schedule) void api.track('clicked')
    nav.buyOffer(discount?.has_discount ? discount.discount_percent : 0)
  }

  return (
    <section className="arc-home" aria-label="Главная">
      <Brand />
      <div className="home-status">
        <p className="status-label">Осталось</p>
        <h1 className="count">
          <span>{days}</span> {daysWord(days)}
        </h1>
        {date && <p>до {date}</p>}
      </div>
      <div className="arc-pair home-stats">
        <button onClick={() => nav.open('devices')}>
          <Devices width={22} height={22} />
          <span>
            <strong>
              <Metric value={devices ? devices.devices.length + ' из ' + devices.device_limit : '—'} />
            </strong>
            <small className="long-label">устройств подключено</small>
            <small className="short-label">Устройства</small>
          </span>
        </button>
        <button onClick={() => nav.open('addons')}>
          <Signal width={22} height={22} />
          <span>
            <strong>
              <Metric value={access.lte} />
            </strong>
            <small className="long-label">LTE-трафика осталось</small>
            <small className="short-label">Остаток LTE</small>
          </span>
        </button>
      </div>
      <div className="arc-actions">
        <Button icon={Wallet} onClick={() => nav.open('tariffs')}>
          Продлить подписку
        </Button>
        <Button icon={Power} variant="secondary" onClick={() => nav.open('connect')}>
          Подключить VPN
        </Button>
      </div>
      {payment.awaiting && (
        <button className="offer" onClick={payment.show}>
          <span>
            <strong>Проверить оплату</strong>
            <small>Ожидаем подтверждение банка</small>
          </span>
          <CaretRight />
        </button>
      )}
      {hasOffer && !payment.awaiting && (
        <button className="offer" data-testid="trial-pre-expiry-offer" onClick={showOffer}>
          <span>
            <strong>
              {discount?.early_schedule
                ? 'Скидка ' + discount.discount_percent + '% на первую покупку'
                : amount
                  ? 'Продлить на месяц за ' + money(amount)
                  : plan
                    ? 'Продлить на месяц за ' + money(plan.price_rub * 100)
                    : 'Условия продления'}
            </strong>
            <small>{discount?.subtext || reminder?.subtext || 'Неиспользованные дни сохранятся'}</small>
          </span>
          <CaretRight />
        </button>
      )}
      {showTrial && trial && !payment.awaiting && (
        <button className="offer trial-extension" onClick={showTrial}>
          <span>
            <strong>
              Ещё {dayLabel(trial.paid_days)} за {money(trial.paid_amount_rub * 100)}
            </strong>
            <small>
              Затем {money(Number(trial.renewal_amount_rub) * 100)} каждые{' '}
              {dayLabel(trial.renewal_period_days)} с автопродлением
            </small>
          </span>
          <CaretRight />
        </button>
      )}
      {(!account || !devices) && <Problem retry={session.refresh}>Часть данных не загрузилась.</Problem>}
      <div className="arc-pair home-shortcuts">
        <button onClick={() => nav.switchTab('friends')}>
          <strong>Пригласи друга</strong>
          <span>
            <ArrowRight width={21} height={21} />
          </span>
          <Illustration name="gift" />
        </button>
        <button onClick={() => nav.switchTab('support')}>
          <strong>Поддержка</strong>
          <span>
            <ArrowRight width={21} height={21} />
          </span>
          <Illustration name="support" />
        </button>
      </div>
    </section>
  )
}
