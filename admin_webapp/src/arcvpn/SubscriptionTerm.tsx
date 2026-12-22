import { useEffect, useState, type FormEvent } from 'react';
import { getJson } from './api';
import { adminDateParts, adminUtcDate } from './profileFormat';

export type Subscription = { id: number; expiresAt: string; disabled: boolean };
type Mode = 'add' | 'subtract' | 'replace';
const choices = { add: 'Прибавить', subtract: 'Вычесть', replace: 'От сегодня' } as const;
const messages: Record<string, string> = {
  user_banned: 'Пользователь заблокирован. Срок не изменён.',
  invalid_days: 'Введите целое число от 1 до 1095.',
  subscription_changed: 'Срок уже изменился. Проверьте текущую дату перед новой операцией.',
  subscription_disabled: 'Доступ отключён. Для включения выберите «От сегодня».',
  subscription_not_found: 'Подписка не найдена. Обновите карточку.',
  term_would_expire: 'Дата окончания должна быть в будущем. Уменьшите число дней.',
  invalid_expiry: 'Не удалось определить дату окончания. Срок не изменён.',
  admin_forbidden: 'Недостаточно прав для изменения подписки.',
};

function display(value: string) {
  const parts = adminDateParts(value);
  return parts ? `${parts.date} · ${parts.time}` : 'Нет даты';
}

function daysLabel(n: number) {
  const last = n % 10;
  if (n % 100 >= 11 && n % 100 <= 14) return 'дней';
  return last === 1 ? 'день' : last >= 2 && last <= 4 ? 'дня' : 'дней';
}

type Props = {
  open: boolean;
  path: string;
  subscription: Subscription;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onSaved: () => Promise<boolean>;
};

export function SubscriptionTerm({ open, path, subscription, busy, setBusy, onSaved }: Props) {
  const { expiresAt, disabled } = subscription;
  const [mode, setMode] = useState<Mode>(disabled ? 'replace' : 'add');
  const [days, setDays] = useState('');
  const [editing, setEditing] = useState<Subscription>();

  function enterDays(value: string) {
    setEditing(subscription);
    setDays(value);
    setNotice(undefined);
    setNow(Date.now());
  }
  const [now, setNow] = useState(Date.now);
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState<{ failed: boolean; text: string }>();
  const [pendingSync, setPendingSync] = useState<Subscription>();
  const [needsRefresh, setNeedsRefresh] = useState(false);
  useEffect(() => {
    if (!open) {
      setDays('');
      setMode(disabled ? 'replace' : 'add');
      if (!pendingSync) setNotice(undefined);
      return;
    }
    setNow(Date.now());
    const interval = window.setInterval(() => setNow(Date.now()), 15000);
    return () => window.clearInterval(interval);
  }, [open, disabled, pendingSync]);

  const end = adminUtcDate(expiresAt)?.getTime();
  const expired = end != null && end <= now;
  const fromToday = mode === 'replace' || expired;
  const count = Number(days);
  const valid = /^\d+$/.test(days) && count >= 1 && count <= 1095;
  const delta = mode === 'subtract' ? -count : count;
  const target = valid && end != null ? (fromToday ? now : end) + delta * 86400000 : null;
  const shortens = end != null && target != null && target < end;
  const stale =
    days && editing && (editing.id !== subscription.id || editing.expiresAt !== expiresAt);
  const issue = stale
    ? messages.subscription_changed
    : disabled && mode !== 'replace'
      ? messages.subscription_disabled
      : end == null
        ? 'Не удалось прочитать текущую дату.'
        : days && !valid
          ? messages.invalid_days
          : mode === 'subtract' && (expired || (target != null && target <= now))
            ? 'Нельзя вычесть столько дней. Дата окончания должна остаться в будущем.'
            : '';
  const action = mode === 'replace' ? 'Установить на' : choices[mode];
  const label = valid
    ? `${action} ${count} ${daysLabel(count)}`
    : mode === 'replace'
      ? 'Установить срок'
      : `${action} дни`;
  const explanation = disabled
    ? 'Доступ отключён. Новый срок включит подписку с текущего момента.'
    : mode === 'replace'
      ? 'Срок будет отсчитан заново. Остаток текущего срока не прибавляется.'
      : expired
        ? 'Подписка истекла. Дни отсчитываются с момента сохранения.'
        : mode === 'subtract'
          ? 'Дни вычитаются из текущего срока.'
          : 'Дни прибавляются к дате окончания. Остаток сохраняется.';
  const locked = busy || needsRefresh || !!pendingSync;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (locked || issue || !target || (disabled && mode !== 'replace')) return;
    if (
      (shortens || disabled) &&
      !window.confirm(
        `${disabled ? 'Включить подписку' : 'Сократить срок'} до ${display(new Date(target).toISOString())} МСК?`,
      )
    )
      return;
    await apply(false);
  }

  async function apply(retry: boolean) {
    if (busy || sending) return;
    const source = retry ? pendingSync : subscription;
    if (!source) return;
    setBusy(true);
    setSending(true);
    setNotice(undefined);
    try {
      const change = retry
        ? { action: 'sync_term' }
        : { action: mode === 'replace' ? 'activate_days' : 'adjust_days', days: delta };
      const result = await getJson(path, {
        method: 'PATCH',
        body: JSON.stringify({
          ...change,
          expected_key_id: source.id,
          expected_expires_at: source.expiresAt,
        }),
      });
      if (!result.ok || !result.panel_synced || !result.expires_at) throw new Error('Unconfirmed');
      setPendingSync(undefined);
      setDays('');
      setMode('add');
      setNotice({
        failed: false,
        text: `${retry ? 'Доступ синхронизирован' : 'Срок изменён'}. Подписка действует до ${display(result.expires_at)} МСК.`,
      });
    } catch (error) {
      const data = (
        error as { data?: { error: string; term_saved?: boolean; expires_at?: string } }
      ).data;
      if (data?.term_saved && data.expires_at) {
        setDays('');
        setPendingSync({ ...source, expiresAt: data.expires_at });
        setNotice({
          failed: true,
          text: `Срок до ${display(data.expires_at)} МСК сохранён, но доступ не синхронизирован. Повторите только синхронизацию.`,
        });
      } else {
        if (data?.error === 'subscription_changed') setPendingSync(undefined);
        if (!data || data.error === 'subscription_changed') setDays('');
        setNotice({
          failed: true,
          text:
            (data && messages[data.error]) ||
            'Нет подтверждения от сервера. Сверьте дату в карточке, прежде чем менять срок повторно.',
        });
      }
    } finally {
      setNeedsRefresh(!(await onSaved().catch(() => false)));
      setNow(Date.now());
      setBusy(false);
      setSending(false);
    }
  }

  return (
    <form className="arc-term" aria-label="Срок подписки" onSubmit={submit}>
      <div className="arc-term-edit">
        <h3>Срок подписки</h3>
        <div className="arc-term-modes" role="group" aria-label="Действие со сроком">
          {(Object.keys(choices) as Mode[]).map((value) => (
            <button
              type="button"
              key={value}
              aria-pressed={mode === value}
              disabled={
                locked || (disabled && value !== 'replace') || (expired && value === 'subtract')
              }
              onClick={() => {
                setMode(value);
                setNotice(undefined);
                setNow(Date.now());
              }}
            >
              {choices[value]}
            </button>
          ))}
        </div>
        <div className="arc-term-days">
          <label>
            Дней
            <input
              type="text"
              inputMode="numeric"
              placeholder="1–1095"
              autoComplete="off"
              aria-invalid={!!issue}
              aria-describedby="term-info"
              value={days}
              disabled={locked}
              onChange={(event) => {
                enterDays(event.target.value.trim());
              }}
            />
          </label>
          {[1, 7, 14, 30].map((n) => (
            <button
              key={n}
              type="button"
              disabled={locked}
              aria-pressed={n === count}
              onClick={() => {
                enterDays(String(n));
              }}
            >
              {mode === 'subtract' ? '−' : mode === 'add' ? '+' : ''}
              {n}
            </button>
          ))}
        </div>
        <p id="term-info" className={issue ? 'text-error-400' : 'text-dark-300'}>
          {issue || explanation}
        </p>
      </div>
      <div className="arc-term-preview">
        <dl aria-live="polite">
          <div>
            <dt>{expired ? 'Истекла' : 'Сейчас до'}</dt>
            <dd>{display(expiresAt)}</dd>
          </div>
          <div>
            <dt>Будет до</dt>
            <dd>{target && !issue ? display(new Date(target).toISOString()) : '—'}</dd>
          </div>
        </dl>
        <p>{shortens && !issue ? 'Срок сократится. ' : ''}Время по Москве</p>
        {pendingSync ? (
          <button
            type="button"
            className="arc-term-submit"
            disabled={busy}
            onClick={() => void apply(true)}
          >
            {sending ? 'Синхронизируем…' : 'Повторить синхронизацию'}
          </button>
        ) : (
          <button type="submit" className="arc-term-submit" disabled={locked || !!issue || !target}>
            {sending ? 'Сохраняем…' : label}
          </button>
        )}
      </div>
      {notice && (
        <p
          className={notice.failed ? 'text-error-400' : 'text-success-400'}
          role={notice.failed ? 'alert' : 'status'}
        >
          {notice.text}
        </p>
      )}
      {needsRefresh && (
        <p role="alert">Не удалось обновить карточку. Перезагрузите страницу для проверки срока.</p>
      )}
    </form>
  );
}
