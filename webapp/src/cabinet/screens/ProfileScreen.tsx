import { useState } from 'react'
import {
  Bell,
  Check,
  CaretRight,
  Copy,
  CreditCard,
  FileText,
  SignOut,
  EnvelopeSimple,
  Devices,
  PaperPlaneTilt,
} from '@phosphor-icons/react'
import { getUser, tg } from '../../lib/telegram'
import { useCabinet } from '../hooks/useCabinet'
import { pendingKey } from '../hooks/usePayment'
import { api } from '../lib/api'
import { dayLabel, saveSession } from '../lib/format'
import { Metric, Row, Problem } from '../components/Controls'
import { Confirm } from '../components/Sheet'

export function ProfileScreen() {
  const { session, nav, copy } = useCabinet()
  const { account, billing, devices, access, status } = session
  const [logout, setLogout] = useState(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [failedPhoto, setFailedPhoto] = useState(false)
  const user = getUser()
  const id = account?.telegram_id ?? status?.telegram_id ?? user?.id
  const username = account?.username || user?.username
  const email = account?.email_verified ? account.email : null
  const accountName = account?.identity_source === 'email' && email?.split('@')[0]
  const name =
    [user?.first_name, user?.last_name].filter(Boolean).join(' ') ||
    account?.first_name ||
    username ||
    (accountName && accountName.length <= 18 ? accountName : 'Мой профиль')
  const idText = String(id ?? '—')
  const splitAt = Math.ceil(idText.length / 2)
  const handle =
    account?.identity_source === 'email' ? email : username && name !== username ? '@' + username : email
  const photo = !failedPhoto && /^https:\/\//.test(user?.photo_url || '') ? user.photo_url : null
  const slots = devices ? devices.devices.length + ' из ' + devices.device_limit : '—'
  const joined = account?.registered_on
  const created = joined ? Date.parse(joined + 'T00:00:00Z') : NaN
  const elapsed = Math.floor(Date.now() / 86400000) - Math.floor(created / 86400000)
  const showAge = Boolean(joined && elapsed >= 0)
  const tariffs = () => nav.open('tariffs')
  async function signOut() {
    setWorking(true)
    try {
      await api.logout()
      for (const key of [pendingKey, 'arcvpn-email-flow', 'arcvpn-paid-trial-dismissed'])
        saveSession(key, null)
      location.assign('/app')
    } catch {
      setError('Не удалось выйти. Повторите попытку.')
      setWorking(false)
    }
  }

  return (
    <section className="arc-profile" aria-label="Профиль">
      <div className="profile-overview">
        <header className="profile-identity">
          <div className="avatar" aria-hidden="true">
            {photo ? (
              <img src={photo} alt="" referrerPolicy="no-referrer" onError={() => setFailedPhoto(true)} />
            ) : (
              Array.from(String(name === 'Мой профиль' ? accountName || 'A' : name))[0]?.toLocaleUpperCase(
                'ru-RU',
              )
            )}
          </div>
          <h1>{name}</h1>
          {handle && (
            <p>
              {handle === email ? (
                <>
                  {handle.split('@')[0]}
                  <wbr />@{handle.split('@')[1]}
                </>
              ) : (
                handle
              )}
            </p>
          )}
          <button className="status-pill" onClick={tariffs}>
            {access.active
              ? access.shortDate
                ? 'Подписка до ' + access.shortDate
                : 'Моя подписка'
              : 'Оформить подписку'}
            <CaretRight size={15} />
          </button>
        </header>
        {!account && <Problem retry={session.refresh}>Не удалось загрузить профиль.</Problem>}
        <div className="arc-pair profile-metrics">
          <button
            className="metric-id"
            aria-label="Скопировать ID"
            disabled={id == null}
            onClick={() => copy(String(id), 'ID скопирован')}
          >
            <span>
              ID
              <Copy size={16} />
            </span>
            <strong>
              {idText.slice(0, splitAt)}
              <wbr />
              {idText.slice(splitAt)}
            </strong>
            <small>Для поддержки</small>
          </button>
          {showAge && joined && (
            <div>
              <span>С нами</span>
              <strong>{elapsed === 0 ? 'Сегодня' : <Metric value={dayLabel(elapsed)} />}</strong>
              <small>
                с <time dateTime={joined}>{joined.split('-').reverse().join('.')}</time>
              </small>
            </div>
          )}
        </div>
      </div>
      <div className="profile-settings">
        <section>
          <h2>Подписка</h2>
          <div className="arc-group">
            <Row icon={Devices} title="Устройства" detail={slots} onClick={() => nav.open('devices')} />
            {tg?.initData && (
              <Row icon={Bell} title="Уведомления" onClick={() => nav.open('notifications')} />
            )}
            <Row
              icon={CreditCard}
              title="Автопродление"
              detail={
                billing
                  ? billing.enabled
                    ? billing.method?.display_title || 'Включено'
                    : 'Выключено'
                  : undefined
              }
              onClick={() => nav.open('billing')}
            />
          </div>
        </section>
        <section>
          <h2>Способы входа</h2>
          <div className="arc-group">
            <Row
              icon={EnvelopeSimple}
              title="Email"
              detail={email || 'Привязать'}
              onClick={() => nav.open('email')}
            />
            <Row
              icon={PaperPlaneTilt}
              title="Telegram"
              detail={!account ? '—' : account.identity_source === 'email' ? 'Не подключён' : 'Подключён'}
              end={account && account.identity_source !== 'email' && <Check size={18} className="success" />}
            />
          </div>
        </section>
        <section>
          <div className="arc-group">
            <Row
              icon={FileText}
              title="Соглашение и конфиденциальность"
              onClick={() => nav.open('agreement')}
            />
          </div>
        </section>
        {!tg?.initData && (
          <button type="button" className="logout" onClick={() => setLogout(true)}>
            <SignOut size={20} /> Выйти из аккаунта
          </button>
        )}
      </div>
      {logout && (
        <Confirm
          close={() => setLogout(false)}
          confirm={signOut}
          busy={working}
          title="Выйти из аккаунта?"
          text="Сеанс в этом браузере завершится. Подписка и подключённые устройства сохранятся."
          action="Выйти"
          danger
          error={error}
        />
      )}
    </section>
  )
}
