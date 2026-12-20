import { useEffect, useRef, useState, type FormEvent } from 'react'
import { EnvelopeSimple, PaperPlaneTilt } from '@phosphor-icons/react'
import { openTelegram, tg } from '../../lib/telegram'
import { Brand, Button, Problem } from '../components/Controls'
import { api } from '../lib/api'
import { readSession, saveSession } from '../lib/format'
import type { ApiFailure } from '../lib/contracts'

type EmailFlow = { email: string; purpose: 'auto' | 'login' | 'register' | 'link'; requestedAt: number }
const key = 'arcvpn-email-flow'

export function EmailForm({ link = false, done }: { link?: boolean; done: () => Promise<void> }) {
  const [saved] = useState(() => {
    const item = readSession<EmailFlow>(key, 600_000)
    return item && (link ? item.purpose === 'link' : ['auto', 'login', 'register'].includes(item.purpose))
      ? item
      : null
  })
  const [email, setEmail] = useState(saved?.email ?? '')
  const [sent, setSent] = useState(Boolean(saved))
  const [purpose, setPurpose] = useState<EmailFlow['purpose']>(saved?.purpose || (link ? 'link' : 'auto'))
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const focus = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (sent) focus.current?.focus()
  }, [sent])
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      if (!sent) {
        await api.request(email.trim(), purpose)
        saveSession(key, { email: email.trim(), purpose, requestedAt: Date.now() })
        setSent(true)
      } else {
        await api.verify(email.trim(), code, purpose)
        saveSession(key, null)
        setCode('')
        setSent(false)
        await done()
      }
    } catch (e) {
      const reason = (e as ApiFailure).reason || ''
      const messages: Record<string, string> = {
        email_unavailable: 'Отправка писем временно недоступна.',
        email_delivery_failed: 'Не удалось доставить письмо. Проверьте адрес и повторите.',
        email_in_use: 'Этот адрес уже привязан к другому аккаунту.',
        try_later: 'Слишком много попыток. Попробуйте через минуту.',
        invalid_code: 'Неверный или просроченный код. Проверьте письмо.',
        invalid_email: 'Проверьте адрес электронной почты.',
      }
      setError(messages[reason] || 'Не удалось продолжить. Проверьте подключение и повторите.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className="arc-email" onSubmit={submit}>
      <label>
        Email
        <input
          type="email"
          placeholder="name@example.com"
          autoComplete="email"
          value={email}
          maxLength={254}
          onChange={(e) => setEmail(e.target.value)}
          disabled={busy || sent}
          required
        />
      </label>
      {sent && (
        <label>
          Код из письма
          <input
            ref={focus}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]{6}"
            maxLength={6}
            placeholder="000000"
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            disabled={busy}
            required
          />
        </label>
      )}
      {error ? <Problem>{error}</Problem> : sent && <p role="status">Введите шесть цифр из письма.</p>}
      <Button
        type="submit"
        icon={sent ? undefined : EnvelopeSimple}
        disabled={busy || (sent ? code.length !== 6 : !email.includes('@'))}
      >
        {busy ? 'Подождите…' : sent ? 'Подтвердить' : link ? 'Получить код' : 'Продолжить по email'}
      </Button>
      {sent && (
        <Button
          variant="quiet"
          disabled={busy}
          onClick={() => {
            saveSession(key, null)
            setCode('')
            setPurpose(link ? 'link' : 'auto')
            setSent(false)
            setError('')
          }}
        >
          Изменить email или запросить код
        </Button>
      )}
    </form>
  )
}

export function LoginScreen({ done }: { done: () => Promise<void> }) {
  const [bot, setBot] = useState<string>()
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (tg?.initData) return
    let canceled = false
    api
      .config()
      .then((result) => {
        if (!canceled) setBot(result.bot_url || '')
      })
      .catch(() => {
        if (!canceled) setBot('')
      })
    return () => {
      canceled = true
    }
  }, [attempt])
  return (
    <main className="arc-page arc-login">
      <Brand />
      <h1>Добро пожаловать</h1>
      <p>
        Войдите в ArcVPN или создайте аккаунт.
        <br />
        Пароль не понадобится.
      </p>
      <EmailForm done={done} />
      {!tg?.initData && (
        <>
          <div className="arc-or">или</div>
          {bot === '' ? (
            <Problem retry={() => setAttempt((n) => n + 1)}>
              Не удалось загрузить вход через Telegram.
            </Problem>
          ) : (
            <Button
              icon={PaperPlaneTilt}
              variant="secondary"
              disabled={!bot}
              onClick={() => openTelegram(bot)}
            >
              Войти через Telegram
            </Button>
          )}
        </>
      )}
      <small>Для новых аккаунтов первый день бесплатно.</small>
    </main>
  )
}
