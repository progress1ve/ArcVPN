import { useEffect, useState } from 'react'
import { Copy, QrCode, PaperPlaneTilt } from '../components/Icons'
import { haptic, openTelegram, tg } from '../../lib/telegram'
import { dayLabel } from '../lib/format'
import { useCabinet } from '../hooks/useCabinet'
import { Button, Header, Problem, Segments } from '../components/Controls'
import { Sheet } from '../components/Sheet'
import { Illustration } from '../components/Illustrations'

function QrSheet({ link, close }: { link: string; close: () => void }) {
  const [src, setSrc] = useState<string>()
  useEffect(() => {
    let closed = false
    import('qrcode')
      .then((module) => module.toDataURL(link, { width: 720, margin: 4, errorCorrectionLevel: 'H' }))
      .then((url) => {
        if (!closed) setSrc(url)
      })
      .catch(() => {
        if (!closed) setSrc('')
      })
    return () => {
      closed = true
    }
  }, [link])
  return (
    <Sheet title="Приглашение" close={close} className="qr-sheet">
      {src ? (
        <img src={src} width="264" height="264" alt="QR-код приглашения" />
      ) : src === '' ? (
        <Problem>Не удалось создать QR-код.</Problem>
      ) : (
        <p role="status">Готовим QR-код…</p>
      )}
      <p>Попросите друга отсканировать код камерой телефона.</p>
    </Sheet>
  )
}

export function ReferralScreen() {
  const {
    session: { referral: ref, refresh, extrasLoading },
    copy,
  } = useCabinet()
  const [type, setType] = useState<'site' | 'tg'>('site')
  const [qr, setQR] = useState(false)
  const site =
    ref?.site_link || (ref?.code ? location.origin + '/invite/' + encodeURIComponent(ref.code) : '')
  const telegram = ref?.telegram_link || ref?.link || ''
  const link = type === 'site' ? site : telegram
  const bonus = ref?.purchase_bonus_days || 0
  const trial = ref?.trial_bonus_days || 0
  async function share() {
    const text =
      bonus > 0 ? 'После первой оплаты в ArcVPN получим по ' + dayLabel(bonus) + '.' : 'Приглашение в ArcVPN'
    if (!tg?.initData && navigator.share) {
      try {
        await navigator.share({ text, url: link })
        return
      } catch (error) {
        if ((error as Error).name === 'AbortError') return
      }
    }
    openTelegram('https://t.me/share/url?' + new URLSearchParams({ url: link, text }))
  }
  if (extrasLoading)
    return (
      <section>
        <Header back={false}>Друзья</Header>
        <p role="status">Загружаем приглашения…</p>
      </section>
    )
  if (!ref || !ref.enabled)
    return (
      <section>
        <Header back={false}>Друзья</Header>
        {ref ? (
          <p>Приглашения сейчас недоступны.</p>
        ) : (
          <Problem retry={refresh}>Не удалось загрузить приглашения.</Problem>
        )}
      </section>
    )
  return (
    <section className="arc-friends">
      <Illustration name="phone" />
      <h1>Приглашайте друзей</h1>
      <p>
        {trial > 0 && 'За первое подключение друга вы получите ' + dayLabel(trial) + '. '}
        {bonus > 0 && (trial ? 'За его первую оплату' : 'За первую оплату друга') + ' — по ' + dayLabel(bonus) + ' каждому.'}
      </p>
      <div className="arc-pair friend-stats">
        <div>
          <small>Приглашено</small>
          <strong>{ref.total_invited ?? '—'}</strong>
        </div>
        <div>
          <small>Получено дней</small>
          <strong>{ref.earned_days ?? '—'}</strong>
        </div>
      </div>
      <Segments
        value={type}
        change={setType}
        label="Вид приглашения"
        options={[
          ['site', 'Для сайта'],
          ['tg', 'Для Telegram'],
        ]}
      />
      {link ? (
        <>
          <button
            className="arc-link"
            onClick={() => copy(link, 'Ссылка скопирована')}
            aria-label="Скопировать ссылку приглашения"
          >
            <span dir="ltr">{link}</span>
            <Copy width={19} height={19} />
          </button>
          <div className="arc-actions">
            <Button icon={PaperPlaneTilt} onClick={share}>
              Пригласить друга
            </Button>
            <Button
              icon={QrCode}
              variant="secondary"
              onClick={() => {
                haptic('light')
                setQR(true)
              }}
            >
              Показать QR-код
            </Button>
          </div>
        </>
      ) : (
        <Problem retry={refresh}>Ссылка пока недоступна.</Problem>
      )}
      {qr && <QrSheet link={link} close={() => setQR(false)} />}
    </section>
  )
}
