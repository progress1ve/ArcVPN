import { useEffect, useState } from 'react'
import { Check, Renewal, Calendar, Wallet, EnvelopeSimple, ChatCircle } from '../components/Icons'
import { haptic } from '../../lib/telegram'
import { api } from '../lib/api'
import { useCabinet } from '../hooks/useCabinet'
import { Button, Header, Legal, Problem, Row } from '../components/Controls'
import { Confirm } from '../components/Sheet'
import { calendar, dateFromServer, dayLabel, money, saveSession } from '../lib/format'
import type { Notifications } from '../lib/contracts'
import { EmailForm } from './LoginScreen'

const choices: [keyof Notifications, string, string][] = [
  ['expiry', 'Срок подписки', 'До окончания подписки и после отключения'],
  ['traffic', 'Остаток трафика', 'Когда трафик обхода заканчивается'],
  ['connection', 'Новое подключение', 'При первом подключении по ссылке'],
]

export function NotificationsScreen() {
  const [values, setValues] = useState<Notifications>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let canceled = false
    setError('')
    api
      .preferences()
      .then((v) => {
        if (!canceled) setValues(v.notifications)
      })
      .catch(() => {
        if (!canceled) setError('Не удалось загрузить настройки.')
      })
    return () => {
      canceled = true
    }
  }, [attempt])
  async function toggle(key: keyof Notifications) {
    if (!values || busy) return
    setBusy(true)
    const previous = values
    const patch = { [key]: !values[key] }
    haptic('light')
    setValues({ ...previous, ...patch })
    setError('')
    try {
      setValues((await api.notify(patch)).notifications)
    } catch {
      setValues(previous)
      setError('Не удалось сохранить настройку.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="arc-settings">
      <Header>Уведомления</Header>
      <p>Выберите, о чём сообщать в Telegram.</p>
      {values ? (
        <div className="arc-group">
          {choices.map(([key, title, detail]) => (
            <button
              key={key}
              role="switch"
              aria-checked={values[key]}
              disabled={busy}
              className="arc-row"
              onClick={() => toggle(key)}
            >
              <span className="row-label">
                <strong>{title}</strong>
                <small>{detail}</small>
              </span>
              <i className="arc-switch" />
            </button>
          ))}
        </div>
      ) : (
        !error && <p role="status">Загружаем настройки…</p>
      )}
      {error && <Problem retry={!values ? () => setAttempt((n) => n + 1) : undefined}>{error}</Problem>}
    </section>
  )
}

export function SettingsScreen() {
  const { session, nav, toast } = useCabinet()
  const { billing, account, refresh } = session
  const [dialog, setDialog] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const email = nav.page === 'email'
  const method = billing?.method

  async function confirm() {
    setBusy(true)
    setError('')
    try {
      if (email) {
        await api.unlink()
        saveSession('arcvpn-email-flow', null)
        toast('Email отвязан')
        await refresh()
      } else {
        await api.disableRenewal()
        session.update({ billing: { enabled: false, provider_ready: billing?.provider_ready ?? false } })
        toast('Автопродление отключено')
      }
      setDialog(false)
    } catch {
      setError('Не удалось выполнить действие. Повторите попытку.')
    } finally {
      setBusy(false)
    }
  }

  if (nav.page === 'agreement')
    return (
      <section className="arc-settings">
        <Header>Соглашение и конфиденциальность</Header>
        <article className="arc-card legal-card">
          <h2>Редакция от 10 сентября 2026</h2>
          <p>
            Условия подписки, оплаты, автопродления и возврата средств, а также правила обработки и хранения
            персональных данных.
          </p>
          <Legal />
        </article>
        <Button icon={ChatCircle} variant="secondary" onClick={() => nav.open('chat')}>
          Задать вопрос поддержке
        </Button>
      </section>
    )

  return (
    <section className="arc-settings">
      <Header>{email ? 'Email' : 'Автопродление'}</Header>
      {email ? (
        <>
          {!account ? (
            <Problem retry={refresh}>Не удалось загрузить способы входа.</Problem>
          ) : account.email_verified ? (
            <>
              <div className="arc-group">
                <Row
                  icon={EnvelopeSimple}
                  title="Подтверждённый email"
                  detail={account.email}
                  end={<Check width={18} height={18} className="success" />}
                />
              </div>
              {account.identity_source === 'email' ? (
                <p>Это единственный способ входа. Для изменения адреса напишите в поддержку.</p>
              ) : (
                <Button variant="danger" onClick={() => setDialog(true)}>
                  Отвязать email
                </Button>
              )}
            </>
          ) : (
            <>
              <p>Добавьте email, чтобы входить в этот же аккаунт вне Telegram.</p>
              {account.email_available === false ? (
                <Problem retry={refresh}>Отправка писем временно недоступна.</Problem>
              ) : (
                <EmailForm
                  link
                  done={async () => {
                    await refresh()
                    toast('Email подтверждён')
                  }}
                />
              )}
            </>
          )}
          <Button variant="quiet" onClick={() => nav.open('chat')}>
            Написать в поддержку
          </Button>
        </>
      ) : session.extrasLoading ? (
        <p role="status">Загружаем настройки…</p>
      ) : !billing ? (
        <Problem retry={refresh}>Не удалось загрузить автопродление.</Problem>
      ) : (
        <>
          <div className="arc-group">
            <Row
              icon={Renewal}
              title={billing.enabled ? 'Автопродление включено' : 'Автопродление выключено'}
              detail={method?.display_title || 'Способ оплаты не привязан'}
            />
            {method?.amount_cents != null && (
              <Row
                icon={Wallet}
                title="Сумма списания"
                detail={
                  money(method.amount_cents) +
                  (method.period_days ? ' за ' + dayLabel(method.period_days) : '')
                }
              />
            )}
            {method?.next_charge_at && (
              <Row
                icon={Calendar}
                title="Следующее списание"
                detail={calendar(dateFromServer(method.next_charge_at))}
              />
            )}
          </div>
          {billing.enabled ? (
            <>
              <p>После отключения подписка продолжит работать до даты окончания.</p>
              <Button variant="danger" onClick={() => setDialog(true)}>
                Отключить и отвязать способ оплаты
              </Button>
            </>
          ) : (
            <>
              <p>Можно включить автопродление, если выбранный способ оплаты его поддерживает.</p>
              <Button variant="secondary" onClick={() => nav.open('tariffs')}>
                Выбрать тариф
              </Button>
            </>
          )}
        </>
      )}
      {dialog && (
        <Confirm
          close={() => {
            setDialog(false)
            setError('')
          }}
          confirm={confirm}
          busy={busy}
          danger
          error={error}
          title={email ? 'Отвязать email?' : 'Отключить автопродление?'}
          action={email ? 'Отвязать' : 'Подтвердить отключение'}
          text={
            email
              ? 'Сеансы в браузерах завершатся. Для входа используйте Telegram.'
              : 'Сохранённый способ оплаты будет удалён. Новых списаний не будет.'
          }
        />
      )}
    </section>
  )
}
