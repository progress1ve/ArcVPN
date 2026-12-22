import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft24Regular, Send24Filled } from '@fluentui/react-icons';
import { access, getJson } from './api';
import { adminDate, adminDateParts, supportStatus } from './profileFormat';

const control =
  'rounded-lg border border-dark-700 bg-dark-900 px-3 py-2 text-sm text-dark-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-400 disabled:opacity-40';
const handoffReason: Record<string, string> = {
  spam: 'Много сообщений подряд',
  diagnosis: 'Не удалось решить проблему',
  payment: 'Вопрос оплаты',
  manager: 'Пользователь попросил менеджера',
  requested: 'Пользователь попросил менеджера',
  provider: 'ИИ не смог получить ответ',
  capacity: 'ИИ занят',
  human: 'Диалог ведёт менеджер',
  manual: 'ИИ выключен менеджером',
};
type ThreadPreview = {
  first_name?: string; username?: string; last_sender?: string; last_is_ai?: number;
  last_message_at?: string; last_message?: string; updated_at?: string;
};

function lastAuthor(row: ThreadPreview) {
  if (row.last_sender === 'user') return row.first_name || (row.username && '@' + row.username) || 'Пользователь';
  if (row.last_is_ai) return 'ИИ-помощник';
  if (row.last_sender === 'admin' || row.last_sender === 'manager') return 'Менеджер';
  return 'Нет сообщений';
}

function messageTime(row: ThreadPreview) {
  const part = adminDateParts(row.last_message_at || row.updated_at);
  if (!part) return '—';
  const today = adminDateParts(new Date().toISOString());
  return part.date === today?.date ? part.time : part.date.slice(0, 5) + ' · ' + part.time;
}

export default function ArcSupport() {
  const navigate = useNavigate();
  const { ticketId } = useParams();
  const id = Number(ticketId) || null;
  const [params] = useSearchParams();
  const [status, setStatus] = useState(params.get('status') === 'waiting' ? 'waiting' : ''),
    [order, setOrder] = useState('newest'),
    [search, setSearch] = useState(''),
    [cursor, setCursor] = useState(0),
    [drafts, setDrafts] = useState<Record<number, string>>({}),
    [notice, setNotice] = useState('');
  const client = useQueryClient();
  const permissions = useQuery({ queryKey: ['arc-support-access'], queryFn: access });
  const canReply =
    permissions.data?.role === 'owner' ||
    permissions.data?.permissions?.includes('*') ||
    permissions.data?.permissions?.includes('support.reply');
  const listing = useQuery({
    queryKey: ['arc-support-list', status, order, search, cursor],
    queryFn: () =>
      getJson(
        `/api/admin/support/threads?${new URLSearchParams({ status, order, q: search, cursor: String(cursor), limit: '25' })}`,
      ),
    refetchInterval: 15000,
  });
  const detail = useQuery({
    queryKey: ['arc-support-thread', id],
    queryFn: () => getJson(`/api/admin/support/threads/${id}`),
    enabled: !!id,
    refetchInterval: 15000,
  });
  const refresh = (threadId: number) => {
    client.invalidateQueries({ queryKey: ['arc-support-unread'] });
    client.invalidateQueries({ queryKey: ['arc-support-list'] });
    client.invalidateQueries({ queryKey: ['arc-support-thread', threadId] });
    client.invalidateQueries({ queryKey: ['arc-user-profile'] });
    client.invalidateQueries({ queryKey: ['ops-waiting'] });
  };
  const reply = useMutation({
    mutationFn: ({ threadId, body }: { threadId: number; body: string }) =>
      getJson(`/api/admin/support/threads/${threadId}`, {
        method: 'POST',
        body: JSON.stringify({ body }),
      }),
    onSuccess: (_data, variables) => {
      setDrafts((prev) => ({ ...prev, [variables.threadId]: '' }));
      if (id === variables.threadId) {
        follow.current = true;
        setNotice('Ответ отправлен.');
      }
      refresh(variables.threadId);
    },
  });
  const changeStatus = useMutation({
    mutationFn: ({ threadId, value }: { threadId: number; value: string }) =>
      getJson(`/api/admin/support/threads/${threadId}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ status: value }),
      }),
    onSuccess: (_data, variables) => {
      if (id === variables.threadId) setNotice('Статус сохранён.');
      refresh(variables.threadId);
    },
  });
  const thread = detail.data?.thread;
  const changeAi = useMutation({
    mutationFn: ({ threadId, enabled }: { threadId: number; enabled: boolean }) =>
      getJson(`/api/admin/support/threads/${threadId}/ai`, {
        method: 'PATCH', body: JSON.stringify({ enabled }),
      }),
    onSuccess: (_data, variables) => {
      if (id === variables.threadId) setNotice(variables.enabled ? 'ИИ включён для новых сообщений пользователя.' : 'ИИ выключен. Диалог ведёт менеджер.');
      refresh(variables.threadId);
    },
  });
  useEffect(() => {
    if (thread?.id) {
      client.invalidateQueries({ queryKey: ['arc-support-unread'] });
      client.invalidateQueries({ queryKey: ['arc-support-list'] });
    }
  }, [thread?.id, detail.dataUpdatedAt, client]);
  const rows = listing.data?.threads || [];
  const draft = id ? drafts[id] || '' : '';
  const host = useRef<HTMLDivElement>(null);
  const inbox = useRef<HTMLElement>(null);
  const history = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const paneHeight = useRef(0);
  const lastId = detail.data?.messages?.at(-1)?.id;
  useLayoutEffect(() => {
    follow.current = true;
    setNotice('');
  }, [id]);
  useLayoutEffect(() => {
    const pane = history.current;
    if (pane && follow.current) pane.scrollTop = pane.scrollHeight;
  }, [id, lastId, notice]);
  useLayoutEffect(() => {
    if (inbox.current) inbox.current.scrollTop = 0;
  }, [status, order, search, cursor]);
  useEffect(() => {
    const viewport = window.visualViewport;
    const root = host.current;
    if (!viewport || !root) return;
    const resize = () => {
      if (viewport.scale === 1) root.style.setProperty('--ticket-height', Math.round(viewport.height) + 'px');
    };
    resize();
    viewport.addEventListener('resize', resize);
    return () => viewport.removeEventListener('resize', resize);
  }, []);
  useEffect(() => {
    const pane = history.current;
    if (!pane || typeof ResizeObserver === 'undefined') return;
    paneHeight.current = pane.clientHeight;
    const observer = new ResizeObserver(() => {
      paneHeight.current = pane.clientHeight;
      if (follow.current) pane.scrollTop = pane.scrollHeight;
    });
    observer.observe(pane);
    return () => observer.disconnect();
  }, [thread?.id]);
  return (
    <div ref={host} className={`admin-support${id ? ' ticket-open' : ''}`}>
      <div className="ticket-toolbar">
        <div className="ticket-title">
          <button type="button" className="ticket-back" aria-label="Вернуться в админку" onClick={() => navigate('/admin')}>
            <ArrowLeft24Regular />
          </button>
          <h1>Тикеты</h1>
          {listing.data && <span aria-label="Всего обращений">{listing.data.total}</span>}
        </div>
        <div className="admin-support-filters">
          <input
            aria-label="Поиск обращений"
            className={`${control} min-w-0 flex-1`}
            placeholder="Имя, @username или Telegram ID"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value.replace(/^@/, ''));
              setCursor(0);
            }}
          />
          <select
            aria-label="Фильтр обращений"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setCursor(0);
            }}
            className={control}
          >
            <option value="">Все статусы</option>
            <option value="waiting">Ждут ответа</option>
            <option value="handoff">Нужен менеджер</option>
            <option value="unread">Непрочитанные</option>
            {Object.entries(supportStatus).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
          <select
            aria-label="Порядок обращений"
            className={`${control} max-w-full`}
            value={order}
            onChange={(e) => {
              setOrder(e.target.value);
              setCursor(0);
            }}
          >
            <option value="newest">Свежие сверху</option>
            <option value="created">По дате создания</option>
            <option value="unreviewed">Давно не прочитаны</option>
            <option value="waiting">Дольше ждут ответа</option>
          </select>
        </div>
      </div>
      <div className="ops-inbox grid min-w-0 gap-4 lg:grid-cols-[minmax(320px,34%)_minmax(0,1fr)]">
        <section
          className={`${id ? 'hidden lg:block' : ''} min-w-0 overflow-hidden rounded-xl border border-dark-700 bg-dark-900/50`}
          ref={inbox}
          aria-label="Список обращений"
        >
          {listing.isLoading && (
            <p role="status" className="p-4 text-dark-400">
              Загружаем обращения…
            </p>
          )}
          {listing.isError && (
            <p role="alert" className="p-4 text-error-400">
              Не удалось загрузить список.{' '}
              <button onClick={() => listing.refetch()}>Повторить</button>
            </p>
          )}
          {listing.data && !rows.length && (
            <p className="p-4 text-sm text-dark-400">Обращений по этому фильтру нет.</p>
          )}
          {rows.map((row: Record<string, any>) => (
            <Link
              key={row.id}
              onClick={() => setNotice('')}
              to={`/admin/tickets/${row.id}`}
              className="ticket-row"
              aria-current={id === row.id ? 'page' : undefined}
            >
              <div className="ticket-line">
                <b>{row.first_name || row.username || `ID ${row.telegram_id}`}</b>
                {row.unread > 0 && <span className="ticket-unread" aria-label={`Непрочитанных: ${row.unread}`}>{row.unread}</span>}
                <time title={adminDate(row.last_message_at || row.updated_at) + ' МСК'}>{messageTime(row)}</time>
              </div>
              <div className="ticket-line ticket-meta">
                <span>Автор · <strong>{lastAuthor(row)}</strong></span>
                <span>{row.ai_handoff_reason && row.status !== 'closed' &&
                  !['human', 'manual'].includes(row.ai_handoff_reason) ? 'Нужен менеджер' : supportStatus[row.status]}</span>
              </div>
              {row.last_message && <p>{row.last_message}</p>}
            </Link>
          ))}
          {listing.data && (cursor > 0 || listing.data.next_cursor != null) && (
            <div className="flex items-center justify-between gap-2 p-3">
              <span className="text-xs text-dark-400">{listing.data.total} обращений</span>
              <div className="flex gap-1">
                <button
                  className={control}
                  aria-label="Предыдущие обращения"
                  disabled={!cursor || listing.isFetching}
                  onClick={() => setCursor(Math.max(0, cursor - 25))}
                >
                  ←
                </button>
                <button
                  className={control}
                  aria-label="Следующие обращения"
                  disabled={listing.data.next_cursor == null || listing.isFetching}
                  onClick={() => setCursor(listing.data.next_cursor)}
                >
                  →
                </button>
              </div>
            </div>
          )}
        </section>
        <section
          className={`${!id ? 'hidden lg:block' : ''} min-w-0 rounded-xl border border-dark-700 bg-dark-900/50 ticket-detail`}
          aria-label="Диалог поддержки"
        >
          {!id && (
            <div className="ops-next">
              <h2>{rows.length ? order === 'newest' ? 'Последнее сообщение' : 'Первое обращение в списке' : listing.isLoading ? 'Загрузка…' : listing.isError ? 'Очередь недоступна' : 'Обращений нет'}</h2>
              {rows.length > 0 && <>
                <strong>{rows[0].first_name || rows[0].username || 'Пользователь'}</strong>
                <p>Автор · {lastAuthor(rows[0])} · {messageTime(rows[0])} МСК</p>
                <p className="line-clamp-2">{rows[0].last_message}</p>
                <Link className="ops-primary" to={'/admin/tickets/' + rows[0].id}>Открыть диалог</Link>
              </>}
            </div>
          )}

          {id && !thread && <button type="button" className="ticket-back ticket-mobile" aria-label="К списку обращений" onClick={() => navigate('/admin/tickets')}>
            <ArrowLeft24Regular />
          </button>}
          {detail.isLoading && id && (
            <p role="status" className="p-4 text-dark-400">
              Загружаем переписку…
            </p>
          )}
          {detail.isError && id && (
            <p role="alert" className="p-4 text-error-400">
              Не удалось загрузить диалог.{' '}
              <button className={control} onClick={() => detail.refetch()}>
                Повторить
              </button>
            </p>
          )}
          {thread && (
            <>
              <header className="ticket-person">
                <button type="button" className="ticket-back ticket-mobile" aria-label="К списку обращений" onClick={() => navigate('/admin/tickets')}>
                  <ArrowLeft24Regular />
                </button>
                <div className="min-w-0 flex-1">
                  <Link
                    className="break-words text-lg font-semibold text-accent-400"
                    to={`/admin/users/${thread.telegram_id}`}
                  >
                    {thread.first_name || thread.username || `ID ${thread.telegram_id}`} →
                  </Link>
                  <p className="mt-1 text-xs text-dark-400">
                    {thread.username ? `@${thread.username} · ` : ''}ID {thread.telegram_id}
                  </p>
                </div>
                <select
                  aria-label="Статус диалога"
                  className={control}
                  disabled={!canReply || changeStatus.isPending || reply.isPending}
                  value={thread.status}
                  onChange={(e) =>
                    changeStatus.mutate({ threadId: thread.id, value: e.target.value })
                  }
                >
                  {Object.entries(supportStatus).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </header>
              <div className="ticket-ai">
                <p title="Ответ менеджера выключает ИИ. Включение действует только для новых сообщений.">
                  {thread.status === 'closed' ? 'Обращение закрыто' :
                    thread.ai_handoff_reason ? handoffReason[thread.ai_handoff_reason] || 'Нужен менеджер' : 'ИИ отвечает на новые сообщения'}
                </p>
                <button type="button" className={`${control} shrink-0`} disabled={!canReply || changeAi.isPending || thread.status === 'closed'}
                  onClick={() => id && changeAi.mutate({ threadId: id, enabled: !!thread.ai_handoff_reason })}>
                  {changeAi.isPending ? 'Сохраняем…' : thread.ai_handoff_reason ? 'Включить ИИ' : 'Выключить ИИ'}
                </button>
              </div>
              <div
                ref={history}
                role="log"
                tabIndex={0}
                className="ticket-history"
                onScroll={(event) => {
                  const pane = event.currentTarget;
                  if (paneHeight.current !== pane.clientHeight) return;
                  follow.current = pane.scrollHeight - pane.clientHeight - pane.scrollTop < 36;
                }}
                aria-label="Сообщения"
              >
                {detail.data!.messages.map((message: Record<string, any>) => (
                  <article
                    data-author={message.sender === 'user' ? 'user' : message.is_ai ? 'ai' : 'manager'}
                    key={message.id}
                    className="p-3"
                  >
                    <div className="flex flex-wrap justify-between gap-2 text-xs">
                      <b
                        className={
                          message.is_ai
                            ? 'text-dark-400'
                            : message.sender === 'user'
                              ? 'text-dark-200'
                              : 'text-accent-300'
                        }
                      >
                        {message.sender === 'user'
                          ? 'Пользователь'
                          : message.is_ai
                            ? 'ИИ-помощник'
                            : 'Менеджер'}
                      </b>
                      <time title={adminDate(message.created_at) + ' МСК'}>{messageTime({ last_message_at: message.created_at })}</time>
                    </div>
                    <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed text-dark-100">
                      {message.body}
                    </p>
                  </article>
                ))}
              </div>
              <form
                className="ticket-compose"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (id && canReply && thread.status !== 'closed' && draft.trim() && !reply.isPending) {
                    setNotice('');
                    reply.mutate({ threadId: id, body: draft.trim() });
                  }
                }}
              >
                <textarea
                  id="manager-reply"
                  aria-label="Ответ менеджера"
                  value={draft}
                  disabled={!canReply || reply.isPending || thread.status === 'closed'}
                  onChange={(e) => id && setDrafts((prev) => ({ ...prev, [id]: e.target.value }))}
                  maxLength={4000}
                  rows={2}
                  placeholder={
                    !canReply ? 'Доступно только чтение' : thread.status === 'closed'
                      ? 'Откройте обращение, чтобы ответить'
                      : 'Написать ответ…'
                  }
                  className={control}
                />
                <button
                  type="submit"
                  className="ops-primary"
                  aria-label="Отправить ответ"
                  title="Ответ появится в кабинете. Пользователь Telegram получит уведомление."
                  disabled={!canReply || !draft.trim() || reply.isPending || thread.status === 'closed'}
                >
                  <Send24Filled aria-hidden />
                  <span>{reply.isPending ? 'Отправляем…' : 'Отправить'}</span>
                </button>
                {([reply, changeStatus, changeAi].some(m => m.isError && m.variables?.threadId === id)) && (
                  <p role="alert" className="text-xs text-error-400">
                    Действие не удалось. Текст ответа сохранён.
                  </p>
                )}
                {notice && (
                  <p role="status" className="text-xs text-success-400">
                    {notice}
                  </p>
                )}
              </form>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
