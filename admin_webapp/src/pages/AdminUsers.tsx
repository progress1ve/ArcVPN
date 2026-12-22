import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { useCurrency } from '../hooks/useCurrency';
import { adminUsersApi, type UserListItem } from '../api/adminUsers';
import { usePlatform } from '../platform/hooks/usePlatform';
import { StatCard } from '@/components/stats';
import { Skeleton, SkeletonGroup } from '@/components/ui/skeleton';
import {
  BackIcon,
  SearchIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  RefreshIcon,
} from '@/components/icons';
import {
  People24Regular as UsersIcon,
  CheckmarkCircle24Regular as SubscriptionIcon,
  PersonAdd24Regular as UserPlusIcon,
  PersonAvailable24Regular,
} from '@fluentui/react-icons';

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    active: 'bg-success-500/20 text-success-400 border-success-500/30',
    blocked: 'bg-error-500/20 text-error-400 border-error-500/30',
    deleted: 'bg-dark-600 text-dark-400 border-dark-500',
    trial: 'bg-accent-500/20 text-accent-400 border-accent-500/30',
    expired: 'bg-warning-500/20 text-warning-400 border-warning-500/30',
    disabled: 'bg-dark-600 text-dark-400 border-dark-500',
  };

  return (
    <span className={`rounded-full border px-2 py-0.5 text-xs ${styles[status] || styles.active}`}>
      {status}
    </span>
  );
}

interface UserRowProps {
  user: UserListItem;
  onClick: () => void;
  formatAmount: (rubAmount: number) => string;
}

function UserRow({ user, onClick, formatAmount }: UserRowProps) {
  const { t } = useTranslation();
  return (
    <div
      role="button"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
          event.preventDefault();
          onClick();
        }
      }}
      onClick={onClick}
      className={`admin-person flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition-colors hover:bg-dark-800 sm:items-center sm:gap-4 sm:p-4 ${user.lte_online ? 'border-accent-500/50 bg-accent-500/10' : 'border-dark-700 bg-dark-800/50 hover:border-dark-600'}`}
    >
      {/* Avatar */}
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent-500 to-accent-700 text-sm font-medium text-white sm:text-base">
        {user.first_name?.[0] || user.username?.[0] || '?'}
      </div>

      {/* Info - flex column on mobile, row on desktop */}
      <div className="min-w-0 flex-1">
        {Number(user.online_devices || 0) === 0 && <p className="ops-seen text-xs text-dark-400">{user.last_activity ? `Последнее подключение: ${new Date(user.last_activity.endsWith('Z') || /[+-]\d\d:\d\d$/.test(user.last_activity) ? user.last_activity : user.last_activity.replace(' ', 'T') + 'Z').toLocaleString('ru-RU')}` : 'Подключений пока нет'}</p>}
        {/* Name and username */}
        <div className="ops-name mb-1 flex flex-col gap-0.5 sm:flex-row sm:items-center sm:gap-2">
          <span className="truncate font-medium text-dark-100">{user.full_name}</span>
          {user.username && (
            <span className="truncate text-xs text-dark-500 sm:text-xs">@{user.username}</span>
          )}
        </div>

        {/* Status badges - wrap on mobile */}
        <div className="mt-1 flex flex-wrap items-center gap-1.5">
          {user.lte_online && <span title="На ноде замечены CDN-соединения к обычным сервисам за последние 3 минуты. Фоновые проверки исключены." className="rounded-full border border-accent-500/40 bg-accent-500/15 px-2 py-0.5 text-xs font-medium text-accent-400">Обход глушилок</span>}
          {user.lte_usage === 'probe' && <span className="text-xs text-dark-400">CDN · только проверки</span>}
          {user.friend_subscription_id && <span className="text-xs text-accent-400">Гостевая ссылка</span>}
          {user.friend_subscription_id && user.subscription_end_date && (
            <span className="text-xs text-dark-400">
              {'До '}{new Date(user.subscription_end_date.replace(' ', 'T') + 'Z').toLocaleDateString('ru-RU')}
            </span>
          )}
          {user.status !== 'active' && <StatusBadge status={user.status} />}
          {user.has_subscription && user.subscription_status && (
            <span
              className={`rounded-full border px-2 py-0.5 text-xs ${
                user.subscription_status === 'active'
                  ? 'border-success-500/30 bg-success-500/20 text-success-400'
                  : ['friend','trial'].includes(user.subscription_status)
                    ? 'border-accent-500/30 bg-accent-500/20 text-accent-400'
                    : user.subscription_status === 'limited'
                      ? 'border-warning-500/30 bg-warning-500/20 text-warning-400'
                      : 'border-warning-500/30 bg-warning-500/20 text-warning-400'
              }`}
            >
              {user.subscription_status === 'friend' ? 'Друг' : user.subscription_status === 'active'
                ? t('admin.users.status.subscription')
                : user.subscription_status === 'trial'
                  ? t('admin.users.status.trial')
                  : user.subscription_status === 'limited'
                    ? t('subscription.trafficLimited')
                    : t('admin.users.status.expired')}
            </span>
          )}
          <span className="text-xs text-dark-400 lg:hidden">
            Основной {(user.main_used_gb ?? user.traffic_used_gb).toFixed(1)} ГБ · LTE {(user.lte_used_gb ?? 0).toFixed(1)} / {user.lte_quota_gb ?? 0} ГБ
          </span>
          {Number(user.online_devices || 0) > 0 && (
            <span className="flex min-w-0 items-center gap-1 text-xs font-medium text-success-400 sm:hidden">
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-success-400" />
              <span className="truncate">
                Онлайн · {user.online_node || `${user.online_devices} устр.`}
              </span>
            </span>
          )}
        </div>
      </div>

      <div className="hidden min-w-[250px] grid-cols-2 gap-5 lg:grid">
        <div>
          <div className="text-[11px] uppercase tracking-wide text-dark-500">Основной трафик</div>
          <div className="mt-1 font-mono text-sm text-dark-100">{(user.main_used_gb ?? user.traffic_used_gb).toFixed(1)} ГБ</div>
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-wide text-dark-500">LTE-трафик</div>
          <div className="mt-1 font-mono text-sm text-dark-100">{(user.lte_used_gb ?? 0).toFixed(1)} / {user.lte_quota_gb ?? 0} ГБ</div>
        </div>
      </div>

      <div className="hidden min-w-[120px] sm:block">
        {Number(user.online_devices || 0) > 0 ? (
          <div><div className="flex items-center gap-2 text-sm font-medium text-success-400"><span className="h-2 w-2 rounded-full bg-success-400" />Онлайн</div><div className="mt-1 max-w-[140px] truncate text-xs text-dark-500">{user.online_node || `${user.online_devices} устр.`}</div></div>
        ) : <div className="text-sm text-dark-500">Не в сети</div>}
      </div>

      <div className="shrink-0 text-right">
        <div className="text-sm font-medium text-dark-100 sm:text-base">
          {formatAmount(user.total_spent_kopeks / 100)}
        </div>
        <div className="hidden text-xs text-dark-500 sm:block">
          Потрачено
        </div>
      </div>

      <ChevronRightIcon />
    </div>
  );
}

export default function AdminUsers() {
  const { t } = useTranslation();
  const { formatWithCurrency } = useCurrency();
  const navigate = useNavigate();
  const { capabilities } = usePlatform();

  const [search, setSearch] = useState('');
  const [params] = useSearchParams();
  const status = params.get('status');
  const [statusFilter, setStatusFilter] = useState<string>(status === 'trial' || status === 'friend' ? status : '');
  const [sortBy, setSortBy] = useState<string>('created_at');
  const [offset, setOffset] = useState(0);

  const limit = 20;

  const usersQuery = useQuery({
    queryKey: ['admin-users', offset, limit, sortBy, search, statusFilter] as const,
    queryFn: () => {
      const params: Record<string, unknown> = { offset, limit, sort_by: sortBy };
      if (search) params.search = search.trim().replace(/^@/, '');
      if (statusFilter) params.status = statusFilter;
      return adminUsersApi.getUsers(params as Parameters<typeof adminUsersApi.getUsers>[0]);
    },
    refetchInterval: 30000,
  });
  const users = usersQuery.data?.users ?? [];
  const total = usersQuery.data?.total ?? 0;
  const loading = usersQuery.isLoading;

  const statsQuery = useQuery({
    queryKey: ['admin-users-stats'] as const,
    queryFn: () => adminUsersApi.getStats(),
  });
  const stats = statsQuery.data ?? null;

  const handleSearch = (e: React.SyntheticEvent) => {
    e.preventDefault();
  };

  const totalPages = Math.ceil(total / limit);
  const currentPage = Math.floor(offset / limit) + 1;

  return (
    <div className="admin-people animate-fade-in">
      {/* Header */}
      <div className="mb-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          {/* Show back button only on web, not in Telegram Mini App */}
          {!capabilities.hasBackButton && (
            <button
              aria-label="В панель администратора"
              onClick={() => navigate('/admin')}
              className="flex h-10 w-10 items-center justify-center rounded-xl border border-dark-700 bg-dark-800 transition-colors hover:border-dark-600"
            >
              <BackIcon />
            </button>
          )}
          <div>
            <h1 className="text-xl font-bold text-dark-100">{t('admin.users.title')}</h1>
            <p className="text-sm text-dark-400">{t('admin.users.subtitle')}</p>
          </div>
        </div>
        <button
          aria-label="Обновить список"
          onClick={() => {
            usersQuery.refetch();
            statsQuery.refetch();
          }}
          className="rounded-lg p-2 transition-colors hover:bg-dark-700"
        >
          <RefreshIcon className={loading ? 'animate-spin' : ''} />
        </button>
      </div>

      <button onClick={() => navigate('/admin/friend-subscriptions')} className="admin-friends"><UserPlusIcon /> Гостевые ссылки</button>

      <div className="ops-segment ops-users-status" role="group" aria-label="Доступ пользователей">
        {[['', 'Все'], ['active', 'Активные'], ['trial', 'Триал'], ['friend', 'Друзья']].map(([key, title]) =>
          <button type="button" key={key} aria-pressed={statusFilter === key} onClick={() => { setStatusFilter(key); setOffset(0); }}>{title}</button>)}
      </div>
      {/* Stats */}
      {stats && (
        <div className="admin-user-stats mb-6 grid grid-cols-3 gap-2 sm:gap-3">
          <StatCard
            label={t('admin.users.stats.total')}
            value={stats.total_users}
            icon={<UsersIcon className="h-5 w-5" />}
            tone="accent"
          />
          <StatCard
            label="С подпиской"
            value={stats.active_users ?? stats.users_with_active_subscription}
            icon={<SubscriptionIcon className="h-5 w-5" />}
            tone="accent"
          />
          <StatCard
            label="Сейчас онлайн"
            value={stats.active_today}
            icon={<PersonAvailable24Regular className="h-5 w-5" />}
            tone="neutral"
          />
        </div>
      )}

      {/* Filters */}
      <div className="ops-user-filters mb-4 flex flex-col gap-3">
        {/* Search fields row */}
        <div className="flex flex-col gap-3 sm:flex-row">
          <form onSubmit={handleSearch} className="flex-1">
            <div className="relative">
              <input
                type="text"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setOffset(0);
                }}
                aria-label={t('admin.users.search')}
                placeholder={t('admin.users.search')}
                className="w-full rounded-xl border border-dark-700 bg-dark-800 py-2 pl-10 pr-4 text-dark-100 placeholder-dark-500 focus:border-dark-600 focus:outline-none"
              />
              <div className="absolute left-3 top-1/2 -translate-y-1/2 text-dark-500">
                <SearchIcon />
              </div>
            </div>
          </form>
        </div>
        {/* Filters row */}
        <div className="flex flex-col gap-3 sm:flex-row">
          <select
            aria-label="Статус подписки"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
            className="rounded-xl border border-dark-700 bg-dark-800 px-3 py-2 text-dark-100"
          >
            <option value="">{t('admin.users.filters.allStatuses')}</option>
            <option value="friend">Друг</option>
            <option value="trial">Пробный доступ</option>
            <option value="online">Сейчас онлайн</option>
            <option value="dormant_7">Не подключались 7 дней</option>
            <option value="dormant_30">Не подключались 30 дней</option>
            <option value="dormant_90">Не подключались 90 дней</option>
            <option value="never_online">Ещё не подключались</option>
            <option value="active">{t('admin.users.status.active')}</option>
            <option value="inactive">Неактивные</option>
          </select>
          <select
            aria-label="Сортировка пользователей"
            value={sortBy}
            onChange={(e) => {
              setSortBy(e.target.value);
              setOffset(0);
            }}
            className="rounded-xl border border-dark-700 bg-dark-800 px-3 py-2 text-dark-100"
          >
            <option value="created_at">{t('admin.users.filters.byDate')}</option>
            <option value="last_activity">{t('admin.users.filters.byActivity')}</option>
            <option value="main_traffic">По основному трафику</option>
            <option value="lte_traffic">По LTE-трафику</option>
            <option value="total_spent">{t('admin.users.filters.bySpent')}</option>
            <option value="subscription_end_date">{t('admin.users.filters.byExpiry')}</option>
          </select>
        </div>
      </div>

      <div className="ops-results" role="status">{loading ? 'Поиск…' : 'Найдено · ' + total}</div>
      {/* Users list */}
      <div className="ops-user-list mb-4">
        {usersQuery.isError ? <p role="alert" className="p-4">Не удалось загрузить пользователей. Обновите список.</p> : loading ? (
          <SkeletonGroup className="space-y-3">
            <Skeleton variant="card" count={3} className="h-16" />
          </SkeletonGroup>
        ) : users.length === 0 ? (
          <div className="py-12 text-center text-dark-400">{t('admin.users.noData')}</div>
        ) : (
          users.map((user) => (
            <UserRow
              key={user.id}
              user={user}
              onClick={() => navigate(user.friend_subscription_id ? "/admin/friend-subscriptions" : `/admin/users/${user.id}`)}
              formatAmount={(amount) => formatWithCurrency(amount)}
            />
          ))
        )}
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between">
          <div className="text-sm text-dark-400">
            {t('admin.users.pagination.showing', {
              from: offset + 1,
              to: Math.min(offset + limit, total),
              total,
            })}
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setOffset(Math.max(0, offset - limit))}
              disabled={offset === 0}
              className="rounded-lg border border-dark-700 bg-dark-800 p-2 transition-colors hover:bg-dark-700 disabled:opacity-50"
            >
              <ChevronLeftIcon />
            </button>
            <span className="px-3 py-2 text-dark-300">
              {currentPage} / {totalPages}
            </span>
            <button
              onClick={() => setOffset(offset + limit)}
              disabled={offset + limit >= total}
              className="rounded-lg border border-dark-700 bg-dark-800 p-2 transition-colors hover:bg-dark-700 disabled:opacity-50"
            >
              <ChevronRightIcon />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
