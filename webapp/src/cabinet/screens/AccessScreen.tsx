import { useEffect } from 'react'
import { tg } from '../../lib/telegram'
import { Brand, Button, Problem } from '../components/Controls'
import { Logout } from '../components/Logout'
import { Devices, Manager, ArrowsClockwise } from '../components/Icons'
import { useCabinet } from '../hooks/useCabinet'
import { dayLabel, money } from '../lib/format'
import { discountFor } from '../lib/offers'
import devicesArt from '../assets/access-devices.svg'

export function AccessScreen({
  activating,
  checkingDay,
  pendingTrial,
  retryFree,
  showTrial,
}: {
  activating: boolean
  checkingDay: boolean
  pendingTrial: boolean
  retryFree?: () => void
  showTrial?: () => void
}) {
  const { session, payment, nav } = useCabinet()
  const { account, catalog, access, refresh, refreshing } = session
  const syncing = payment.state === 'success'
  const review = payment.state === 'review'
  const trial = showTrial && account?.trial_offer
  const monthly = catalog?.tariffs.filter((plan) => plan.period_months === 1 && plan.price_rub > 0) ?? []
  const starting = monthly
    .map((plan) => ({
      plan,
      cents: (account && discountFor(account, plan)) ?? plan.price_rub * 100,
    }))
    .sort((a, b) => a.cents - b.cents)[0]
  const limit = Math.max(0, ...monthly.map((plan) => plan.device_limit))
  const support = session.status?.links?.support_url

  useEffect(() => {
    if (activating || payment.awaiting) return
    const resume = () => {
      if (!document.hidden) void refresh()
    }
    const timer = syncing || checkingDay ? window.setTimeout(resume, 3000) : undefined
    document.addEventListener('visibilitychange', resume)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', resume)
    }
  }, [syncing, checkingDay, activating, payment.awaiting, refresh])

  const header = (
    <header className="access-header">
      <Brand />
      <Logout compact />
    </header>
  )

  if (activating || checkingDay || retryFree || syncing || review || pendingTrial || payment.awaiting) {
    return (
      <section className="access-state">
        {header}
        <div role="status">
          <h1>
            {activating || checkingDay
              ? 'Активируем бесплатный день'
              : retryFree
                ? 'Не удалось активировать бесплатный день'
                : syncing
                  ? 'Подключаем подписку'
                  : review
                    ? 'Платёж на проверке'
                    : 'Ожидаем оплату'}
          </h1>
          {!activating && !checkingDay && !retryFree && (
            <p>
              {syncing || review
                ? 'Оплата получена. Повторно платить не нужно.'
                : 'Завершите оплату в приложении банка и проверьте статус.'}
            </p>
          )}
        </div>
        {!activating && (
          <div className="arc-actions">
            {payment.awaiting ? (
              <Button onClick={payment.show}>Проверить оплату</Button>
            ) : (
              <Button disabled={refreshing} onClick={retryFree || refresh} icon={ArrowsClockwise}>
                {retryFree ? 'Повторить' : refreshing ? 'Проверяем…' : 'Обновить статус'}
              </Button>
            )}
            {(review || pendingTrial) && support?.startsWith('https://') && (
              <a className="arc-btn secondary" href={support} target="_blank" rel="noopener">
                Помощь с оплатой
              </a>
            )}
          </div>
        )}
      </section>
    )
  }

  return (
    <section className="access-intro" aria-label="Подписка ArcVPN">
      {header}
      <div className="access-heading">
        <h1>
          {access.primary ? (
            <>
              Продлите <span>подписку</span>
            </>
          ) : (
            <>
              Одна подписка <br />
              <span>для всех устройств</span>
            </>
          )}
        </h1>
        {access.primary && (
          <p>
            {access.date ? 'Срок подписки истёк ' + access.date + '.' : 'Срок подписки истёк.'} Выберите
            тариф, чтобы снова подключиться.
          </p>
        )}
      </div>
      <div className="access-hero">
        <img src={devicesArt} alt="" width="360" height="180" />
        <h2>Основной трафик без ограничений</h2>
        <p>iOS, Android, Windows и macOS</p>
      </div>
      <div className="access-benefits">
        <div>
          <Devices width={26} height={26} />
          <h2>{limit > 1 ? 'До ' + limit + ' устройств' : 'Один аккаунт'}</h2>
          <p>Зависит от тарифа</p>
        </div>
        <div>
          <Manager width={26} height={26} />
          <h2>Поддержка</h2>
          <p>Поможем с настройкой</p>
        </div>
      </div>
      <footer className="access-cta">
        {!account || !catalog?.tariffs.length ? (
          <Problem retry={refresh}>
            {session.missingAccount && tg?.initData
              ? 'Для оплаты нажмите «Старт» в боте ArcVPN и вернитесь сюда.'
              : 'Не удалось загрузить условия подписки.'}
          </Problem>
        ) : (
          <>
            {trial && (
              <>
                <Button onClick={showTrial}>
                  {dayLabel(trial.paid_days)} за {money(trial.paid_amount_rub * 100)}
                </Button>
                <small>
                  Затем {money(Number(trial.renewal_amount_rub) * 100)} каждые{' '}
                  {dayLabel(trial.renewal_period_days)} с автопродлением
                </small>
              </>
            )}
            <Button
              variant={trial ? 'secondary' : 'primary'}
              onClick={() => nav.open('tariffs', starting?.plan)}
            >
              {trial ? 'Все тарифы' : 'Выбрать тариф'}
              {!trial && starting && ' от ' + money(starting.cents)}
            </Button>
          </>
        )}
      </footer>
    </section>
  )
}
