import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import {
  ArrowUp,
  Check,
  CaretRight,
  PlusCircle,
  ArrowSquareOut,
  Headset,
  ChatCircle,
} from '../components/Icons'
import { haptic, selectionHaptic } from '../../lib/telegram'
import { Header, Problem } from '../components/Controls'
import { Sheet } from '../components/Sheet'
import { api } from '../lib/api'
import { dateFromServer } from '../lib/format'
import type { ApiFailure, Message, Thread } from '../lib/contracts'

const topics = [
  [
    'VPN не подключается',
    'Здравствуйте! VPN не подключается. Помогите, пожалуйста, восстановить подключение.',
  ],
  [
    'Не открывается сайт или приложение',
    'Здравствуйте! При включённом VPN не открывается сайт или приложение. Помогите подобрать рабочий профиль.',
  ],
  [
    'Оплата и подписка',
    'Здравствуйте! После оплаты подписка не активировалась. Пожалуйста, проверьте платёж.',
  ],
  [
    'VPN постоянно отключается',
    'Здравствуйте! VPN часто отключается. Помогите найти причину и проверить настройки.',
  ],
  [
    'Низкая скорость',
    'Здравствуйте! Очень медленно загружаются страницы и приложения. Помогите проверить соединение и выбрать локацию.',
  ],
]
const guides = new Map([
  ['https://www.happ.su/main/dev-docs/routing', 'Happ · маршрутизация'],
  ['https://www.happ.su/main', 'Happ · версии приложения'],
  ['https://docs.incy.cc/routing/', 'INCY · маршрутизация'],
  ['https://docs.incy.cc/deep-links/', 'INCY · импорт подписки'],
])

function day(date: Date) {
  if (Number.isNaN(date.getTime())) return ''
  const today = new Date()
  if (date.toDateString() === today.toDateString()) return 'Сегодня'
  today.setDate(today.getDate() - 1)
  if (date.toDateString() === today.toDateString()) return 'Вчера'
  return date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })
}

function Bubble({ item, previous }: { item: Message; previous?: Message }) {
  const date = dateFromServer(item.created_at)
  const mine = item.sender === 'user'
  const source = item.is_ai && item.body.match(/\n\n[^\n]+ — (https:\/\/\S+)$/)
  const guide = source && guides.has(source[1]) ? source[1] : ''
  return (
    <>
      {(!previous || dateFromServer(previous.created_at).toDateString() !== date.toDateString()) && (
        <div className="chat-date">{day(date)}</div>
      )}
      <article className={'bubble' + (mine ? ' outgoing' : '')}>
        {!mine && (
          <span className="chat-avatar" aria-hidden="true">
            <img
              src={import.meta.env.BASE_URL + 'assets/arc-flow/arc-logo.svg'}
              width="18"
              height="18"
              alt=""
            />
          </span>
        )}
        {!mine && <strong>{item.is_ai ? 'ИИ-помощник' : 'Поддержка ArcVPN'}</strong>}
        <p>{guide && source ? item.body.slice(0, source.index) : item.body}</p>
        {guide && (
          <a href={guide} target="_blank" rel="noopener noreferrer">
            {guides.get(guide)}
            <ArrowSquareOut width={14} height={14} />
          </a>
        )}
        {!Number.isNaN(date.getTime()) && (
          <time dateTime={date.toISOString()}>
            {date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}
          </time>
        )}
      </article>
    </>
  )
}

export function ChatScreen({ draft, setDraft }: { draft: string; setDraft: (value: string) => void }) {
  const [messages, setMessages] = useState<Message[]>([])
  const [ai, setAi] = useState<Thread['ai']>()
  const [managerId, setManagerId] = useState<number | null>()
  const [requested, setRequested] = useState(false)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [choosing, setChoosing] = useState(false)
  const [error, setError] = useState('')
  const [fetchError, setFetchError] = useState(false)
  const area = useRef<HTMLTextAreaElement>(null)
  const history = useRef<HTMLDivElement>(null)
  const latest = useRef(0)
  const follow = useRef(true)
  const lastPoll = useRef(0)
  const fetching = useRef(false)
  const revision = useRef(0)
  const active = useRef(true)

  const accept = useCallback((thread: Thread, updateState: boolean) => {
    if (!active.current) return
    const incoming = [...(thread.messages || []), thread.message, thread.assistant_message].filter(
      (m): m is Message => Boolean(m),
    )
    if (incoming.length) {
      const current = history.current
      follow.current =
        Boolean(thread.message) ||
        !current ||
        current.scrollHeight - current.clientHeight - current.scrollTop < 80
      setMessages((previous) => {
        const byId = new Map(previous.map((item) => [item.id, item]))
        for (const msg of incoming) byId.set(msg.id, msg)
        return Array.from(byId.values()).sort((a, b) => a.id - b.id)
      })
    }
    if (!updateState) return
    if (thread.ai) setAi(thread.ai)
    if ('manager_message_id' in thread) setManagerId(thread.manager_message_id)
    if ('manager_requested' in thread) setRequested(Boolean(thread.manager_requested))
  }, [])

  const poll = useCallback(async () => {
    if (!active.current || fetching.current || document.hidden) return
    const previous = revision.current
    fetching.current = true
    lastPoll.current = Date.now()
    try {
      const thread = await api.history(latest.current)
      if (!active.current) return
      // Only a completed history page can advance the cursor. A concurrent send may skip unseen replies.
      for (const item of thread.messages || []) latest.current = Math.max(latest.current, item.id)
      accept(thread, previous === revision.current && previous % 2 === 0)
      setFetchError(false)
    } catch {
      setFetchError(true)
    } finally {
      fetching.current = false
      setLoading(false)
    }
  }, [accept])

  useEffect(() => {
    active.current = true
    void poll()
    const timer = setInterval(() => {
      if (ai?.pending || Date.now() - lastPoll.current >= 5000) void poll()
    }, 1000)
    document.addEventListener('visibilitychange', poll)
    return () => {
      active.current = false
      clearInterval(timer)
      document.removeEventListener('visibilitychange', poll)
    }
  }, [poll, ai?.pending])
  useLayoutEffect(() => {
    const node = history.current
    if (node && follow.current) node.scrollTop = node.scrollHeight
  }, [messages, ai?.pending, managerId, requested])
  useLayoutEffect(() => {
    function resize() {
      if (!area.current) return
      area.current.style.height = 'auto'
      area.current.style.height =
        Math.min(area.current.scrollHeight, Math.min(innerHeight * 0.28, 220)) + 'px'
    }
    resize()
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [draft])

  async function send(e?: FormEvent) {
    e?.preventDefault()
    if (busy || !draft.trim()) return
    revision.current++
    setBusy(true)
    setError('')
    try {
      const result = await api.send(draft.trim())
      accept(result, true)
      setDraft('')
      haptic('light')
    } catch (e) {
      setError(
        (e as ApiFailure).reason === 'try_later'
          ? 'Много сообщений подряд. Подождите минуту.'
          : 'Не удалось отправить. Попробуйте ещё раз.',
      )
    } finally {
      revision.current++
      setBusy(false)
      lastPoll.current = 0
    }
  }
  async function request() {
    if (!managerId || requested || busy) return
    setBusy(true)
    revision.current++
    setError('')
    try {
      accept(await api.manager(managerId), true)
      haptic('success')
    } catch {
      setError('Не удалось позвать менеджера. Попробуйте ещё раз.')
    } finally {
      revision.current++
      setBusy(false)
      lastPoll.current = 0
    }
  }

  return (
    <section className="arc-chat">
      <Header
        sub={
          ai?.handoff
            ? 'Диалог передан поддержке'
            : ai?.enabled
              ? 'ИИ-помощник и поддержка'
              : 'Чат с поддержкой'
        }
      >
        Поддержка ArcVPN
      </Header>
      <div ref={history} className="chat-history" role="log" aria-live="polite" aria-label="История диалога">
        {loading ? (
          <p role="status">Загружаем диалог…</p>
        ) : (
          !messages.length &&
          !fetchError && (
            <div className="chat-empty">
              <ChatCircle width={36} height={36} />
              <h2>Чем помочь?</h2>
              <p>Напишите сообщение или выберите тему.</p>
            </div>
          )
        )}
        {messages.map((item, i) => (
          <div key={item.id} className="chat-entry">
            <Bubble item={item} previous={messages[i - 1]} />
            {item.is_ai &&
              item.id === managerId &&
              (requested ? (
                <span className="manager-flag" role="status">
                  <Check width={16} height={16} />
                  Менеджер приглашён
                </span>
              ) : (
                <button className="manager-button" onClick={request} disabled={busy}>
                  <Headset width={17} height={17} />
                  Позвать менеджера
                </button>
              ))}
          </div>
        ))}
        {ai?.pending && !ai.handoff && (
          <p className="chat-typing" role="status">
            ИИ-помощник печатает…
          </p>
        )}
      </div>
      {fetchError && <Problem retry={poll}>Не удалось обновить диалог.</Problem>}
      {error && <Problem>{error}</Problem>}
      <form className="composer" onSubmit={send}>
        <button
          type="button"
          aria-label="Выбрать тему"
          className="circle"
          disabled={busy}
          onClick={() => setChoosing(true)}
        >
          <PlusCircle width={24} height={24} />
        </button>
        <textarea
          ref={area}
          rows={1}
          placeholder="Сообщение"
          aria-label="Сообщение"
          value={draft}
          maxLength={2000}
          onChange={(e) => setDraft(e.target.value)}
          readOnly={busy}
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing &&
              matchMedia('(pointer:fine)').matches
            ) {
              e.preventDefault()
              void send()
            }
          }}
        />
        <button disabled={busy || !draft.trim()} className="circle" aria-label="Отправить">
          <ArrowUp width={22} height={22} />
        </button>
      </form>
      {choosing && (
        <Sheet title="Выберите тему" close={() => setChoosing(false)}>
          <div className="arc-group">
            {topics.map(([title, text]) => (
              <button
                key={title}
                className="arc-row"
                onClick={() => {
                  selectionHaptic()
                  setDraft([draft.trim(), text].filter(Boolean).join('\n\n').slice(0, 2000))
                  setChoosing(false)
                  requestAnimationFrame(() => area.current?.focus())
                }}
              >
                <strong>{title}</strong>
                <CaretRight width={18} height={18} />
              </button>
            ))}
          </div>
        </Sheet>
      )}
    </section>
  )
}
