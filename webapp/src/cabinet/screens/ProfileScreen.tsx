import { useState } from 'react'
import {
  Bell,
  Check,
  CaretRight,
  Renewal,
  FileText,
  EnvelopeSimple,
  Devices,
  PaperPlaneTilt,
} from '../components/Icons'
import { getUser, tg } from '../../lib/telegram'
import { getTelegramPhoto, isTelegramPhotoReady } from '../lib/avatar'
import { useCabinet } from '../hooks/useCabinet'
import { dayLabel } from '../lib/format'
import { Metric, Row, Problem } from '../components/Controls'
import { Logout } from '../components/Logout'

export function ProfileScreen() {
  const { session, nav } = useCabinet()
  const { account, billing, devices, access, referral } = session
  const [failedPhoto, setFailedPhoto] = useState<string | null>(null)
  const [loadedPhoto, setLoadedPhoto] = useState<string | null>(null)
  const user = getUser()
  const bonusDays = referral?.earned_days
  const username = account?.username || user?.username
  const email = account?.email_verified ? account.email : null
  const accountName = account?.identity_source === 'email' && email?.split('@')[0]
  const name =
    [user?.first_name, user?.last_name].filter(Boolean).join(' ') ||
    account?.first_name ||
    username ||
    (accountName && accountName.length <= 18 ? accountName : 'Мой профиль')
  const handle =
    account?.identity_source === 'email' ? email : username && name !== username ? '@' + username : email
  const url = getTelegramPhoto()
  const photo = url === failedPhoto ? null : url
  const photoReady = photo && (photo === loadedPhoto || isTelegramPhotoReady(photo))
  const slots = devices ? devices.devices.length + ' из ' + devices.device_limit : '—'
  const joined = account?.registered_on
  const created = joined ? Date.parse(joined + 'T00:00:00Z') : NaN
  const elapsed = Math.floor(Date.now() / 86400000) - Math.floor(created / 86400000)
  const showAge = Boolean(joined && elapsed >= 0)
  const tariffs = () => nav.open('tariffs')
  return (
    <section className="arc-profile" aria-label="Профиль">
      <div className="profile-overview">
        <header className="profile-identity">
          {photo && photoReady && (
            <div className="avatar-backdrop" aria-hidden="true">
              <img src={photo} alt="" referrerPolicy="no-referrer" />
            </div>
          )}
          <div className="avatar" aria-hidden="true">
            {(!photo || !photoReady) &&
              Array.from(String(name === 'Мой профиль' ? accountName || 'A' : name))[0]?.toLocaleUpperCase('ru-RU')}
            {photo && (
              <img
                key={photo}
                src={photo}
                alt=""
                referrerPolicy="no-referrer"
                fetchPriority="high"
                decoding="async"
                className={photoReady ? undefined : 'loading'}
                onLoad={() => setLoadedPhoto(photo)}
                onError={() => setFailedPhoto(photo)}
              />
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
            <CaretRight width={15} height={15} />
          </button>
        </header>
        {!account && <Problem retry={session.refresh}>Не удалось загрузить профиль.</Problem>}
        <div className="arc-pair profile-metrics">
          <button className="metric-bonus" onClick={() => nav.switchTab('friends')}>
            <span>
              Бонусы
              <CaretRight width={16} height={16} />
            </span>
            <strong>{bonusDays == null ? '—' : <Metric value={dayLabel(bonusDays)} />}</strong>
            <small>За друзей</small>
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
              icon={Renewal}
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
              detail={
                email ? (
                  <span className="account-email" title={email}>
                    {email}
                  </span>
                ) : (
                  'Привязать'
                )
              }
              onClick={() => nav.open('email')}
            />
            <Row
              icon={PaperPlaneTilt}
              title="Telegram"
              detail={!account ? '—' : account.identity_source === 'email' ? 'Не подключён' : 'Подключён'}
              end={
                account &&
                account.identity_source !== 'email' && <Check width={18} height={18} className="success" />
              }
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
        <Logout />
      </div>
    </section>
  )
}
