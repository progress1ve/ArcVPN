import { useEffect, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { useCurrency } from '@/hooks/useCurrency';
import type { UserListItem } from '@/api/adminUsers';
import { getUsers, userListItem, usersStats } from '@/arcvpn/api';
import { adminDate, adminDateParts } from '@/arcvpn/profileFormat';
import { usePermissionStore } from '@/store/permissions';
import { backTo } from '@/components/admin/AdminBackButton';
import { StatCard } from '@/components/stats';
import { Skeleton, SkeletonGroup } from '@/components/ui/skeleton';
import { SearchIcon, ChevronLeftIcon, ChevronRightIcon, RefreshIcon } from '@/components/icons';
import {
  People24Regular,
  CheckmarkCircle24Regular,
  PersonAdd24Regular,
  PersonAvailable24Regular,
} from '@fluentui/react-icons';
import './people.css';

const statuses = [
  ['', 'Все статусы'],
  ['active', 'Активные'],
  ['paid', 'Платные'],
  ['trial', 'Триал'],
  ['friend', 'Друзья'],
  ['expiring', 'Истекают ≤ 7 дн.'],
  ['expired', 'Срок истёк'],
  ['no_subscription', 'Без подписки'],
  ['blocked', 'Заблокированы'],
  ['inactive', 'Неактивные'],
  ['online', 'Сейчас онлайн'],
  ['dormant_7', 'Офлайн 7 дней'],
  ['dormant_30', 'Офлайн 30 дней'],
  ['dormant_90', 'Офлайн 90 дней'],
  ['never_online', 'Не заходили'],
];
const sorts = [
  ['created_at', 'Сначала новые'],
  ['last_activity', 'Сейчас онлайн'],
  ['oldest_activity', 'Давно офлайн'],
  ['subscription_end_date', 'По сроку'],
  ['main_traffic', 'По трафику'],
  ['lte_traffic', 'По LTE-трафику'],
  ['total_spent', 'По расходам'],
];

type Person = UserListItem & { account_id: number };
function accessLabel(person: Person) {
  if (person.status === 'blocked') return 'Заблокирован';
  if (person.friend_subscription_id) return 'Гостевая ссылка';
  if (!person.has_subscription) return 'Без подписки';
  const labels: Record<string, string> = {
    disabled: 'Доступ отключён',
    expired: 'Срок истёк',
    friend: 'Друг',
    trial: 'Триал',
    active: 'Активна',
  };
  return labels[person.subscription_status ?? ''] ?? 'Нет данных';
}

function summaryCsv(people: Person[]) {
  // Aggregates only. No account IDs, names, email, links or user-provided strings.
  const groups = new Map<string, { count: number; main: number; lte: number; rub: number }>();
  for (const person of people) {
    const label = accessLabel(person);
    const group = groups.get(label) ?? { count: 0, main: 0, lte: 0, rub: 0 };
    group.count++;
    group.main += person.main_used_gb ?? person.traffic_used_gb;
    group.lte += person.lte_used_gb ?? 0;
    group.rub += person.total_spent_kopeks / 100;
    groups.set(label, group);
  }
  const lines = ['Доступ;Пользователи;Основной ГБ;LTE ГБ;Потрачено ₽'];
  for (const [label, group] of groups) {
    lines.push(
      [
        label,
        group.count,
        ...[group.main, group.lte, group.rub].map((value) => value.toFixed(2).replace('.', ',')),
      ].join(';'),
    );
  }
  const url = URL.createObjectURL(
    new Blob(['\uFEFF', lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = 'arcvpn-access-summary.csv';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function UserRow({
  user,
  known,
  manage,
  checked,
  onSelect,
}: {
  user: Person;
  known: boolean;
  manage: boolean;
  checked: boolean;
  onSelect: () => void;
}) {
  const location = useLocation();
  const { formatWithCurrency } = useCurrency();
  const guest = user.friend_subscription_id;
  const to = guest
    ? manage
      ? '/admin/friend-subscriptions?guest=' + guest
      : null
    : '/admin/users/' + user.id;
  const online = known && Number(user.online_devices) > 0;
  const expiry = adminDateParts(user.subscription_end_date);
  const label = accessLabel(user);
  const muted = ['Без подписки', 'Срок истёк', 'Доступ отключён'].includes(label);
  const content = (
    <>
      <span className="people-id">
        <span className="people-initial" aria-hidden="true">
          {Array.from(user.full_name)[0]?.toLocaleUpperCase()}
        </span>
        <span className="min-w-0">
          <b className="block truncate">{user.full_name}</b>
          <small>
            {guest
              ? 'Общий доступ'
              : user.telegram_id > 0
                ? user.username
                  ? '@' + user.username
                  : 'ID ' + user.telegram_id
                : 'Сайт · #' + user.account_id}
          </small>
        </span>
      </span>
      <span className="people-access">
        <span
          className={
            user.status === 'blocked'
              ? 'text-error-400'
              : muted
                ? 'text-dark-400'
                : user.subscription_status === 'active'
                  ? 'text-success-400'
                  : 'text-accent-400'
          }
        >
          {label}
        </span>
        {expiry && (
          <small>
            {user.subscription_status === 'expired' ? '' : 'До '}
            {expiry.date}
          </small>
        )}
      </span>
      <span className="people-presence">
        <span className={online ? 'text-success-400' : 'text-dark-400'}>
          {!known
            ? 'Онлайн неизвестен'
            : online
              ? user.lte_online
                ? 'Онлайн · LTE'
                : 'Онлайн'
              : 'Не в сети'}
        </span>
        <small title="Время по Москве">
          {online
            ? user.online_node || 'Подключён'
            : user.last_activity
              ? adminDate(user.last_activity)
              : 'Нет подключений'}
        </small>
        {user.lte_usage === 'probe' && <small>CDN · только проверки</small>}
      </span>
      <span className="people-traffic">
        {(user.main_used_gb ?? user.traffic_used_gb).toFixed(1)} ГБ
        <small>
          LTE {(user.lte_used_gb ?? 0).toFixed(1)} / {user.lte_quota_gb ?? 0} ГБ
        </small>
      </span>
      <span className="people-spent">
        {formatWithCurrency(user.total_spent_kopeks / 100)}
        <small>Потрачено</small>
      </span>
      {to && <ChevronRightIcon />}
    </>
  );
  return (
    <div className="admin-person people-row" data-checked={checked}>
      <label className="people-check">
        <input
          type="checkbox"
          checked={checked}
          aria-label={'Выбрать ' + user.full_name}
          onChange={onSelect}
        />
      </label>
      {to ? (
        <Link className="people-detail" to={to} {...backTo(location)}>
          {content}
        </Link>
      ) : (
        <div className="people-detail">{content}</div>
      )}
    </div>
  );
}

export default function AdminUsers() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const manage = usePermissionStore((state) => state.hasPermission('subscriptions:manage'));
  const search = (params.get('search') || '').slice(0, 100);
  const [input, setInput] = useState(search);
  const status = statuses.find(([key]) => key === params.get('status'))?.[0] ?? '';
  const sort = sorts.find(([key]) => key === params.get('sort'))?.[0] ?? 'created_at';
  const page = Math.max(1, Math.min(1_000_000, Math.floor(Number(params.get('page')) || 1)));
  const limit = [20, 50, 100].find((n) => n === Number(params.get('limit'))) ?? 20;
  const offset = (page - 1) * limit;
  const [selection, select] = useState<number[]>([]);
  useEffect(() => {
    setInput(search);
  }, [search]);
  useEffect(() => {
    select([]);
  }, [location.search]);

  function update(patch: Record<string, string>, replace = false) {
    const next = new URLSearchParams(params);
    next.delete('page');
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace });
  }
  useEffect(() => {
    if (input.trim() === search) return;
    const timer = window.setTimeout(() => {
      const next = new URLSearchParams(params);
      next.delete('page');
      if (input.trim()) next.set('search', input.trim());
      else next.delete('search');
      setParams(next, { replace: true });
    }, 320);
    return () => window.clearTimeout(timer);
  }, [input, search, params, setParams]);

  const list = useQuery({
    queryKey: ['admin-users', offset, limit, sort, search, status],
    queryFn: async () => {
      const result = await getUsers({
        offset,
        limit,
        sort_by: sort,
        search: search.trim().replace(/^@/, ''),
        status,
      });
      return {
        people: result.users.map((row: Record<string, unknown>) => ({
          ...userListItem(row),
          account_id: row.id,
        })) as Person[],
        total: Number(result.total),
        live: result.presence_source === 'remnawave',
      };
    },
    refetchInterval: 30000,
  });
  const stats = useQuery({
    queryKey: ['admin-users-stats'],
    queryFn: usersStats,
    staleTime: 30000,
    refetchInterval: 60000,
  });
  const users = list.data?.people ?? [];
  const total = list.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / limit));
  const selected = users.filter((user) => selection.includes(user.id));
  const all = users.length > 0 && selected.length === users.length;
  useEffect(() => {
    if (!list.data || page <= pages) return;
    const next = new URLSearchParams(params);
    if (pages === 1) next.delete('page');
    else next.set('page', String(pages));
    setParams(next, { replace: true });
  }, [list.data, page, pages, params, setParams]);

  function reset() {
    setInput('');
    setParams({});
  }
  function changePage(target: number) {
    update({ page: target === 1 ? '' : String(target) });
    document.querySelector('.people-filters')?.scrollIntoView({ block: 'start' });
  }
  const filtered = Boolean(search || status || sort !== 'created_at' || input || limit !== 20);

  return (
    <div className="admin-people animate-fade-in">
      <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1>Пользователи</h1>
        <div className="flex items-center gap-2">
          {manage && (
            <Link
              aria-label="Гостевые ссылки"
              title="Гостевые ссылки"
              className="people-guests inline-flex items-center gap-2 rounded-xl bg-dark-800 px-4 py-2 text-sm"
              to="/admin/friend-subscriptions"
              {...backTo(location)}
            >
              <PersonAdd24Regular />
              <span>Гостевые ссылки</span>
            </Link>
          )}
          <button
            aria-label="Обновить список"
            className="rounded-xl bg-dark-800 p-2"
            onClick={() => {
              void list.refetch();
              void stats.refetch();
            }}
          >
            <RefreshIcon className={list.isFetching ? 'animate-spin' : ''} />
          </button>
        </div>
      </header>
      <div
        className="admin-user-stats mb-5 grid grid-cols-3 gap-2 sm:gap-3"
        role="group"
        aria-label="По всей базе"
      >
        {[
          { key: '', label: 'Всего', value: stats.data?.total_users, icon: <People24Regular /> },
          {
            key: 'active',
            label: 'С подпиской',
            value: stats.data?.active_users,
            icon: <CheckmarkCircle24Regular />,
          },
          {
            key: 'online',
            label: 'Онлайн',
            value: stats.data?.active_today,
            icon: <PersonAvailable24Regular />,
          },
        ].map(({ key, label, value, icon }) => (
          <button
            key={key}
            className="min-w-0 text-left"
            aria-pressed={status === key}
            onClick={() => update({ status: key })}
          >
            <StatCard
              label={label}
              value={value ?? '—'}
              icon={icon}
              loading={stats.isLoading}
              tone={status === key ? 'accent' : 'neutral'}
            />
          </button>
        ))}
      </div>
      {stats.isError && (
        <p role="alert" className="mb-3 text-sm text-dark-400">
          Не удалось обновить сводку.
        </p>
      )}
      <form
        className="people-filters ops-user-filters"
        onSubmit={(event) => {
          event.preventDefault();
          update({ search: input.trim() }, true);
        }}
      >
        <div className="relative min-w-0">
          <input
            type="search"
            maxLength={100}
            aria-label="Поиск пользователей"
            placeholder="Имя, @ник, ID или email"
            className="w-full py-2 pl-10 pr-3"
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-dark-400">
            <SearchIcon />
          </span>
        </div>
        <select
          aria-label="Статус подписки"
          value={status}
          onChange={(e) => update({ status: e.target.value })}
        >
          {statuses.map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </select>
        <select
          aria-label="Сортировка пользователей"
          value={sort}
          onChange={(e) => update({ sort: e.target.value })}
        >
          {sorts.map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </select>
      </form>
      <div className="people-tools">
        <span role="status">
          {list.isLoading ? 'Поиск…' : list.data ? 'Найдено · ' + total : 'Нет данных'}
        </span>
        {filtered && (
          <button className="text-accent-400" onClick={reset}>
            Сбросить
          </button>
        )}
        {users.length > 0 && (
          <label className="ml-auto flex items-center gap-2">
            <input
              type="checkbox"
              checked={all}
              ref={(node) => {
                if (node) node.indeterminate = !all && selected.length > 0;
              }}
              onChange={() => select(all ? [] : users.map((user) => user.id))}
            />{' '}
            Вся страница
          </label>
        )}
      </div>
      {selected.length > 0 && (
        <div className="people-tools people-summary">
          <span>Выбрано · {selected.length}</span>
          <button
            className="rounded-lg bg-dark-800 px-4 text-accent-400"
            onClick={() => summaryCsv(selected)}
          >
            Сводка без личных данных · CSV
          </button>
          <button className="text-dark-300" onClick={() => select([])}>
            Снять выбор
          </button>
        </div>
      )}
      {list.data && !list.data.live && (
        <p role="status" className="mb-3 text-sm text-dark-400">
          Нет данных в реальном времени. Фильтры активности опираются на последнюю синхронизацию.
        </p>
      )}
      {list.isError && (
        <p role="alert" className="mb-3 text-sm text-error-400">
          {list.data ? 'Список мог устареть.' : 'Не удалось загрузить пользователей.'}{' '}
          <button className="text-accent-400" onClick={() => list.refetch()}>
            Повторить
          </button>
        </p>
      )}
      <div className="ops-user-list mb-4">
        {list.isLoading ? (
          <SkeletonGroup className="space-y-3">
            <Skeleton variant="card" count={3} className="h-16" />
          </SkeletonGroup>
        ) : list.data && !users.length ? (
          <div className="px-4 py-10 text-center text-dark-400">Пользователей не найдено</div>
        ) : (
          users.map((user) => (
            <UserRow
              key={user.id}
              user={user}
              known={Boolean(list.data?.live)}
              manage={manage}
              checked={selection.includes(user.id)}
              onSelect={() =>
                select((prev) =>
                  prev.includes(user.id) ? prev.filter((id) => id !== user.id) : [...prev, user.id],
                )
              }
            />
          ))
        )}
      </div>
      {total > 20 && (
        <nav aria-label="Страницы пользователей" className="people-pages">
          <label className="flex items-center gap-2 text-sm text-dark-400">
            Показывать
            <select value={limit} onChange={(e) => update({ limit: e.target.value })}>
              {[20, 50, 100].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
          <div className="flex items-center gap-3">
            <button
              aria-label="Предыдущая страница"
              onClick={() => changePage(page - 1)}
              disabled={page === 1}
              className="rounded-lg bg-dark-800 p-2 disabled:opacity-40"
            >
              <ChevronLeftIcon />
            </button>
            <span>
              {page} / {pages}
            </span>
            <button
              aria-label="Следующая страница"
              onClick={() => changePage(page + 1)}
              disabled={page === pages}
              className="rounded-lg bg-dark-800 p-2 disabled:opacity-40"
            >
              <ChevronRightIcon />
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
