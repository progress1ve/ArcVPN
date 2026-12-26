import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AdminBackButton } from '@/components/admin';
import { usePermissionStore } from '@/store/permissions';
import { useQueueFilters } from './useQueueFilters';
import { roleNames } from './navigation';
import { getJson } from './api';
import { adminDate } from './profileFormat';

function Screen({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="ops-controls">
      <header className="mb-5 flex flex-wrap items-center gap-3">
        <AdminBackButton />
        <h1>{title}</h1>
      </header>
      {children}
    </section>
  );
}

function Load({
  query,
}: {
  query: { isError: boolean; isLoading: boolean; refetch: () => unknown };
}) {
  if (query.isLoading) return <p role="status">Загрузка…</p>;
  if (query.isError)
    return (
      <div className="control-row" role="alert">
        Не удалось обновить данные
        <button className="ops-refresh" onClick={() => query.refetch()}>
          Повторить
        </button>
      </div>
    );
  return null;
}

function useSave(path: string, method: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      getJson(path, { method, body: JSON.stringify(payload) }),
    onSuccess: (data) => {
      client.setQueryData([path], data);
      void client.invalidateQueries({ queryKey: ['audit-page'] });
    },
    onError: () => void client.invalidateQueries({ queryKey: [path] }),
    retry: false,
  });
}

function SaveResult({ error, done }: { error: Error | null; done: boolean }) {
  const code = (error as { data?: { error?: string } })?.data?.error;
  if (error)
    return (
      <p role="alert" className="text-error-300">
        {code === 'assignment_changed' || code === 'settings_changed'
          ? 'Данные уже изменились. Проверьте текущее состояние и повторите действие.'
          : code === 'protected_assignment'
            ? 'Эта учётная запись защищена от изменений.'
            : 'Не удалось подтвердить запись. Обновите страницу и проверьте состояние.'}
      </p>
    );
  return done ? (
    <p role="status" className="text-success-400">
      Изменения сохранены
    </p>
  ) : null;
}

function Confirmation({
  children,
  busy,
  cancel,
  submit,
}: {
  children: ReactNode;
  busy: boolean;
  cancel: () => void;
  submit: () => void;
}) {
  return (
    <div className="control-confirm" role="group" aria-label="Подтверждение">
      <div>{children}</div>
      <div className="flex flex-wrap gap-2">
        <button className="ops-refresh" disabled={busy} onClick={cancel}>
          Отмена
        </button>
        <button className="ops-primary" disabled={busy} onClick={submit}>
          {busy ? 'Сохраняем…' : 'Подтвердить'}
        </button>
      </div>
    </div>
  );
}

const scopes: Record<string, string> = {
  '*': 'Все разделы и действия, управление доступом и настройками',
  'overview.read': 'Статистика, профили, трафик и платежи',
  'nodes.diagnose': 'Диагностика нод',
  'catalog.manage': 'Управление каталогом',
  'campaigns.manage': 'Кампании',
  'promocodes.manage': 'Промокоды',
  'support.read': 'Чтение тикетов',
  'support.reply': 'Ответы и статусы тикетов',
  'audit.read': 'Журнал событий',
  'subscriptions.manage': 'Управление подписками',
  'expenses.manage': 'Управление расходами',
  'backups.read': 'Просмотр резервных копий',
  'backups.create': 'Создание копий',
};
type Assignment = { telegram_id: number; role: string; updated_at?: string };
type Change = { telegram_id: number; role: string; expected_role: string | null; revoke: boolean };

export function AdminRoles() {
  const path = '/api/admin/roles';
  const query = useQuery({ queryKey: [path], queryFn: () => getJson(path) });
  const save = useSave(path, 'POST');
  const [id, setId] = useState('');
  const [role, setRole] = useState('viewer');
  const [pending, setPending] = useState<Change | null>(null);
  const items: Assignment[] = query.data?.assignments || [];
  const fixed: number[] = query.data?.protected_ids || [];
  const all = [
    ...items,
    ...fixed
      .filter((n) => !items.some((item) => item.telegram_id === n))
      .map((telegram_id) => ({ telegram_id, role: 'owner' }) as Assignment),
  ];
  const current = all.find((a) => a.telegram_id === Number(id))?.role;
  const locked = (n: number) => fixed.includes(n) || query.data?.current === n;
  const valid = /^[1-9]\d{0,15}$/.test(id) && Number(id) < 2 ** 52 && !locked(Number(id));
  const prepare = (revoke = false) => {
    if (!valid || pending || save.isPending) return;
    save.reset();
    setPending({
      telegram_id: Number(id),
      role: revoke ? '' : role,
      expected_role: current ?? null,
      revoke,
    });
  };
  return (
    <Screen title="Роли и права">
      <Load query={query} />
      {query.data && (
        <div className="control-split">
          <div className="control-card">
            <h2>Администраторы · {all.length}</h2>
            {!all.length && <p>Нет назначений для Telegram</p>}
            {all.map((item) => (
              <div key={item.telegram_id} className="control-row">
                <div>
                  <strong>{item.telegram_id}</strong>
                  <p>
                    {roleNames[item.role]}
                    {item.updated_at && ' · ' + adminDate(item.updated_at)}
                  </p>
                </div>
                {locked(item.telegram_id) ? (
                  <small>{query.data.current === item.telegram_id ? 'Вы' : 'Конфигурация'}</small>
                ) : (
                  <button
                    disabled={!!pending || query.isError}
                    className="ops-refresh"
                    onClick={() => {
                      setId(String(item.telegram_id));
                      setRole(item.role);
                      save.reset();
                      document.getElementById('access-role')?.focus();
                    }}
                  >
                    Изменить
                  </button>
                )}
              </div>
            ))}
            <p>
              Вход по паролю даёт права владельца. Свою роль и записи из конфигурации здесь изменить
              нельзя.
            </p>
          </div>
          <div className="control-card">
            <h2>{current ? 'Изменить роль' : 'Назначить роль'}</h2>
            <fieldset disabled={!!pending || query.isError} className="grid min-w-0 gap-4">
              <label>
                Telegram ID
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="off"
                  maxLength={16}
                  className="input"
                  value={id}
                  onChange={(e) => {
                    setId(e.target.value.trim());
                    save.reset();
                  }}
                />
              </label>
              {id && !valid && (
                <p role="alert">
                  {locked(Number(id)) ? 'Защищённая запись' : 'Проверьте числовой Telegram ID'}
                </p>
              )}
              <label>
                Роль
                <select
                  id="access-role"
                  value={role}
                  onChange={(e) => {
                    setRole(e.target.value);
                    save.reset();
                  }}
                >
                  {Object.keys(query.data.roles).map((key) => (
                    <option key={key} value={key}>
                      {roleNames[key] || key}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                {query.data.roles[role]?.map((scope: string) => scopes[scope] || scope).join(' · ')}
              </p>
              {!pending && (
                <div className="flex flex-wrap gap-2">
                  <button
                    className="ops-primary"
                    onClick={() => prepare()}
                    disabled={!valid || current === role}
                  >
                    {current ? 'Сменить роль' : 'Дать доступ'}
                  </button>
                  {current && (
                    <button
                      className="ops-refresh text-error-300"
                      disabled={!valid}
                      onClick={() => prepare(true)}
                    >
                      Отозвать доступ
                    </button>
                  )}
                </div>
              )}
            </fieldset>
            {pending && (
              <Confirmation
                busy={save.isPending}
                cancel={() => setPending(null)}
                submit={() =>
                  save.mutate(pending, {
                    onSettled: () => setPending(null),
                    onSuccess: () => {
                      setId('');
                      setRole('viewer');
                    },
                  })
                }
              >
                <strong>Telegram ID {pending.telegram_id}</strong>
                <p>
                  {roleNames[pending.expected_role || ''] || 'Без доступа'} →{' '}
                  {roleNames[pending.role] || 'Без доступа'}
                </p>
                {pending.role === 'owner' && (
                  <b className="text-warning-300">
                    Пользователь получит полный контроль над сервисом.
                  </b>
                )}
              </Confirmation>
            )}
            <SaveResult error={save.error} done={save.isSuccess} />
          </div>
        </div>
      )}
    </Screen>
  );
}

type Plan = {
  product_code: string;
  name: string;
  period_months: number;
  duration_days: number;
  price_rub: number;
  device_limit: number;
  traffic_limit_gb: number;
  lte_quota_gb: number;
  lte_cycle_days: number;
};

export function AdminSettings() {
  const path = '/api/admin/settings';
  const query = useQuery({ queryKey: [path], queryFn: () => getJson(path) });
  const save = useSave(path, 'PATCH');
  const canEdit = usePermissionStore((s) => s.hasPermission('settings:manage'));
  const [expected, setExpected] = useState<boolean | null>(null);
  const { option, update } = useQueueFilters();
  const plans: Plan[] = query.data?.tariffs || [];
  const periods = [...new Set(plans.map((t) => t.period_months))].sort((a, b) => a - b);
  const period = Number(option('period', periods.map(String))) || periods[0];
  const enabled = query.data?.trial_enabled;
  return (
    <Screen title="Тарифы и настройки">
      <Load query={query} />
      {query.data && (
        <>
          <div className="control-card">
            <div className="control-row">
              <div>
                <h2>Пробный доступ в Telegram</h2>
                <p>
                  {enabled ? 'Включён' : 'Отключён'} · Базовый срок {query.data.trial_days} дн.
                </p>
              </div>
              {canEdit && expected === null && (
                <button
                  className="ops-refresh"
                  disabled={query.isError}
                  onClick={() => {
                    save.reset();
                    setExpected(enabled);
                  }}
                >
                  {enabled ? 'Отключить' : 'Включить'}
                </button>
              )}
            </div>
            {expected !== null && (
              <Confirmation
                busy={save.isPending}
                cancel={() => setExpected(null)}
                submit={() =>
                  save.mutate(
                    { trial_enabled: !expected, expected },
                    { onSettled: () => setExpected(null) },
                  )
                }
              >
                <strong>
                  {expected ? 'Отключить' : 'Включить'} выдачу новых пробных подписок?
                </strong>
                <p>
                  Изменение коснётся новых активаций в боте. Уже выданные подписки сохранят срок.
                  Настройку можно вернуть.
                </p>
              </Confirmation>
            )}
            <SaveResult error={save.error} done={save.isSuccess} />
          </div>
          <div className="control-row">
            <h2>Тарифы в продаже</h2>
            {!!periods.length && (
              <div className="ops-segment">
                {periods.map((m) => (
                  <button key={m} aria-pressed={period === m} onClick={() => update({ period: m })}>
                    {m} мес.
                  </button>
                ))}
              </div>
            )}
          </div>
          {!plans.length && <p>В каталоге нет доступных тарифов</p>}
          <div className="control-plans">
            {plans
              .filter((plan) => plan.period_months === period)
              .map((plan) => (
                <article key={plan.product_code} className="control-card">
                  <h2>{plan.name}</h2>
                  <strong className="text-2xl">
                    {plan.price_rub.toLocaleString('ru-RU')} ₽{' '}
                    <small>за {plan.duration_days} дн.</small>
                  </strong>
                  <dl>
                    {[
                      ['Устройств', plan.device_limit],
                      [
                        'Основной трафик',
                        plan.traffic_limit_gb ? plan.traffic_limit_gb + ' ГБ' : 'Безлимит',
                      ],
                      [
                        'LTE',
                        plan.lte_quota_gb
                          ? plan.lte_quota_gb + ' ГБ / ' + plan.lte_cycle_days + ' дн.'
                          : 'Нет',
                      ],
                    ].map(([key, v]) => (
                      <div className="control-row" key={key}>
                        <dt>{key}</dt>
                        <dd>{v}</dd>
                      </div>
                    ))}
                  </dl>
                </article>
              ))}
          </div>
        </>
      )}
    </Screen>
  );
}

const actionNames: Record<string, string> = {
  'friend.create': 'Создание гостевой ссылки',
  'friend.delete': 'Отзыв гостевой ссылки',
  'balancers.publish': 'Публикация балансировщиков',
  'admin.login': 'Вход',
  'admin.logout': 'Выход',
  'rbac.assign': 'Назначение роли',
  'rbac.revoke': 'Отзыв доступа',
  'rbac.denied': 'Недостаточно прав',
  'subscription.manage': 'Изменение подписки',
  'support.reply': 'Ответ на тикет',
  'support.status': 'Статус тикета',
  'support.ai': 'Автоответы',
  'trial.enable': 'Включение пробного доступа',
  'trial.disable': 'Отключение пробного доступа',
  'expense.create': 'Новый расход',
  'expense.delete': 'Удаление расхода',
  'catalog.update': 'Каталог',
  'campaign.create': 'Новая кампания',
  'campaign.update': 'Изменение кампании',
  'promocode.create': 'Новый промокод',
  'promocode.update': 'Изменение промокода',
  'node.preflight': 'Проверка сервера',
  'node.lte_probe': 'Проверка LTE',
  'backup.create': 'Резервная копия',
};
type AuditEntry = {
  id: number;
  created_at: string;
  action: string;
  actor_id?: string;
  category: string;
  outcome: string;
};
const statusNames: Record<string, string> = {
  success: 'Успешно',
  ok: 'Успешно',
  denied: 'Отказ',
  forbidden: 'Отказ',
  started: 'Запущено',
  failed: 'Ошибка',
  error: 'Ошибка',
  panel_sync_failed: 'Ошибка синхронизации',
  completed: 'Завершено',
};

export function AdminAudit() {
  const { input, search, setInput, option, update, cursor } = useQueueFilters();
  const days = option('days', ['1', '7', '30', '90'], '7');
  const status = option('status', ['denied', 'issue', 'success']);
  const translate = Object.entries(actionNames).find(
    ([, name]) => name.toLowerCase() === search.trim().toLowerCase(),
  );
  const params = new URLSearchParams({
    view: 'page',
    days,
    status,
    q: translate?.[0] || search.trim(),
    before: String(cursor),
    limit: '30',
  });
  const query = useQuery({
    queryKey: ['audit-page', String(params)],
    queryFn: () => getJson('/api/admin/audit?' + params),
    refetchInterval: cursor ? false : 60000,
  });
  const counts = query.data?.counts;
  const rows: AuditEntry[] = query.data?.events || [];
  return (
    <Screen title="Журнал событий">
      <div className="control-row">
        <input
          type="search"
          className="input flex-1 basis-60"
          aria-label="Действие или ID администратора"
          list="audit-actions"
          value={input}
          maxLength={80}
          placeholder="Действие или ID администратора"
          onChange={(e) => setInput(e.target.value)}
        />
        <datalist id="audit-actions">
          {Object.values(actionNames).map((name) => (
            <option key={name}>{name}</option>
          ))}
        </datalist>
        <select
          aria-label="Период журнала"
          value={days}
          onChange={(e) => update({ days: e.target.value })}
        >
          <option value="1">За сутки</option>
          {[7, 30, 90].map((d) => (
            <option key={d} value={d}>
              За {d} дней
            </option>
          ))}
        </select>
        <button
          className="ops-refresh"
          disabled={query.isFetching}
          onClick={() => (cursor ? update({ cursor: 0 }) : query.refetch())}
        >
          Обновить
        </button>
      </div>
      <div className="flex flex-wrap gap-2">
        {[
          ['', 'Все'],
          ['issue', 'Проблемы'],
          ['denied', 'Отказы'],
          ['success', 'Успешные и запуски'],
        ].map(([k, label]) => (
          <button
            key={k}
            className="ops-refresh"
            aria-pressed={status === k}
            onClick={() => update({ status: k })}
          >
            {label} ·{' '}
            {counts ? (k ? counts[k] : counts.denied + counts.issue + counts.success) : '—'}
          </button>
        ))}
      </div>
      <Load query={query} />
      {query.data && (
        <div className="control-card">
          {!rows.length && <p>Нет событий по выбранным условиям</p>}
          {rows.map((event) => (
            <div key={event.id} className="control-event">
              <div>
                <strong>{actionNames[event.action] || event.action}</strong>
                <p>
                  {event.actor_id === 'password-session'
                    ? 'Вход по паролю'
                    : event.actor_id
                      ? 'ID ' + event.actor_id
                      : 'Без идентификатора'}
                </p>
              </div>
              <span
                className={
                  event.category === 'issue'
                    ? 'text-error-300'
                    : event.category === 'denied'
                      ? 'text-warning-300'
                      : 'text-success-400'
                }
              >
                {statusNames[event.outcome] || event.outcome}
              </span>
              <small>{adminDate(event.created_at)} МСК</small>
            </div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {!!cursor && (
          <button className="ops-refresh" onClick={() => update({ cursor: 0 })}>
            К последним
          </button>
        )}
        {!!query.data?.next && (
          <button
            className="ops-refresh"
            onClick={() => {
              update({ cursor: query.data?.next });
              window.scrollTo(0, 0);
            }}
          >
            Ранее
          </button>
        )}
      </div>
    </Screen>
  );
}
