import { lazy, Suspense } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowClockwise24Regular } from '@fluentui/react-icons';
import { backTo } from '@/components/admin/AdminBackButton';
import { AcquisitionStats } from '@/components/admin/AcquisitionStats';
import { SectionHeading } from '@/components/admin/SectionHeading';
import { StatCard } from '@/components/stats';
import { PageSkeleton, Skeleton } from '@/components/ui/skeleton';
import { dashboardStats, getJson, getOverview, resetOverview } from '@/arcvpn/api';
import { WeekSummary, type WeekData } from '@/arcvpn/WeekSummary';
import { rubles } from '@/arcvpn/profileFormat';
import { usePermissionStore } from '@/store/permissions';
import { formatUptime } from '@/utils/format';
import AdminPayments from './AdminPayments';
import './adminFinance.css';

const Chart = lazy(() =>
  import('@/components/sales-stats/SimpleAreaChart').then((m) => ({ default: m.SimpleAreaChart })),
);

type Cohort = {
  month: string;
  buyers: number;
  active: number;
  free: number;
  inactive: number;
  repeat_buyers: number;
};

const percent = (part: number, total: number) =>
  total
    ? (part / total).toLocaleString('ru-RU', { style: 'percent', maximumFractionDigits: 1 })
    : '—';

function Retention() {
  const { data, isPending, isError } = useQuery({
    queryKey: ['admin-retention'],
    queryFn: () =>
      getJson('/api/admin/acquisition?scope=retention') as Promise<{ cohorts: Cohort[] }>,
  });
  if (isPending) return <p role="status">Загружаем данные о покупателях…</p>;
  if (isError || !data?.cohorts)
    return <p role="alert">Не удалось загрузить данные об удержании.</p>;
  const rows = data.cohorts;
  if (!rows.length)
    return <p className="ops-empty">За последние шесть месяцев первых покупок не было.</p>;
  const sum = (field: Exclude<keyof Cohort, 'month'>) => rows.reduce((n, r) => n + r[field], 0);
  const buyers = sum('buyers');
  const active = sum('active');
  const lost = sum('inactive');
  const repeat = sum('repeat_buyers');
  return (
    <section className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Что стало с новыми покупателями</h2>
        <p className="mt-1 text-sm text-dark-400">
          Первая оплата подписки за последние шесть календарных месяцев · МСК
        </p>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label="Покупатели"
          value={buyers}
          subValue={'Бесплатный доступ сейчас · ' + sum('free')}
        />
        <StatCard
          label="Удержание"
          value={percent(active, buyers)}
          tone="accent"
          subValue={'Платный доступ · ' + active}
        />
        <StatCard label="Отток" value={percent(lost, buyers)} subValue={'Нет доступа · ' + lost} />
        <StatCard
          label="Покупали повторно"
          value={percent(repeat, buyers)}
          subValue={'Покупателей · ' + repeat}
        />
      </div>
      <div className="card space-y-5">
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-dark-300">
          <span>
            <i className="finance-key" />
            Платный доступ
          </span>
          <span>
            <i className="finance-key free" />
            Пробный или в подарок
          </span>
          <span>
            <i className="finance-key inactive" />
            Нет доступа
          </span>
        </div>
        {rows.map((row) => (
          <div className="finance-cohort" key={row.month}>
            <div>
              <strong>
                {new Date(row.month + '-01T12:00Z').toLocaleDateString('ru-RU', {
                  month: 'long',
                  year: 'numeric',
                  timeZone: 'UTC',
                })}
              </strong>
              <small>Покупателей · {row.buyers}</small>
            </div>
            <div>
              <div className="finance-track" aria-hidden="true">
                <i style={{ flex: row.active }} />
                <i className="free" style={{ flex: row.free }} />
                <i className="inactive" style={{ flex: row.inactive }} />
              </div>
              <small>
                Платный · {row.active}　Бесплатный · {row.free}　Без доступа · {row.inactive}
              </small>
            </div>
            <div>
              <strong>{percent(row.active, row.buyers)}</strong>
              <small>Покупали снова · {row.repeat_buyers}</small>
            </div>
          </div>
        ))}
        <p className="text-sm text-dark-400">
          В каждом месяце собраны пользователи с первой покупкой подписки. Статус доступа
          проверяется на сегодня. Повторные покупки считаются отдельно. У свежих групп было меньше
          времени на продление.
        </p>
      </div>
    </section>
  );
}

export default function AdminDashboard() {
  const navigate = useNavigate();
  const location = useLocation();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const canPay = usePermissionStore((s) => s.hasPermission('payments:read'));
  const canReport = usePermissionStore((s) => s.hasPermission('sales_stats:read'));
  const canMonitor = usePermissionStore((s) => s.hasPermission('remnawave:read'));
  const canViewUsers = usePermissionStore((s) => s.hasPermission('users:read'));
  const tabs = [
    ['overview', 'Обзор'],
    ['acquisition', 'Привлечение'],
    ['retention', 'Удержание'],
    ...(canPay ? [['payments', 'Платежи']] : []),
    ...(canMonitor ? [['system', 'Система']] : []),
  ];
  const section = tabs.find(([key]) => params.get('section') === key)?.[0] ?? 'overview';
  const displayOverview = section === 'overview' || section === 'system';
  const overview = useQuery({
    queryKey: ['admin-dashboard-stats'],
    queryFn: getOverview,
    enabled: displayOverview,
    refetchInterval: 60_000,
  });
  const weekly = useQuery({
    queryKey: ['ops-overview-payments'],
    queryFn: () => getJson('/api/admin/payments?summary_only=1') as Promise<WeekData>,
    enabled: section === 'overview' && canPay,
    refetchInterval: 60_000,
  });
  const refresh = () => {
    resetOverview();
    const keys =
      section === 'overview'
        ? ['admin-dashboard-stats', 'ops-overview-payments']
        : section === 'payments'
          ? ['ops-payments']
          : section === 'system'
            ? ['admin-dashboard-stats']
            : ['admin-' + section];
    for (const key of keys) void client.invalidateQueries({ queryKey: [key] });
  };

  if (displayOverview && overview.isLoading)
    return (
      <PageSkeleton variant="admin" leading={1} titleWidth="w-56" className="space-y-6">
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <StatCard loading />
          <StatCard loading />
          <StatCard loading />
          <StatCard loading />
        </div>
        <Skeleton variant="card" count={2} className="h-40" />
      </PageSkeleton>
    );
  const raw = overview.data;
  const stats = raw ? dashboardStats(raw) : null;
  const subs = stats?.subscriptions;
  const financial = stats?.financial;
  const nodes = stats?.nodes;
  const online = stats?.online_users;
  return (
    <div className="finance-page animate-fade-in space-y-5">
      <div className="ops-heading">
        <SectionHeading
          title="Статистика"
          description="Подписки и продажи · МСК"
          onBack={() => navigate('/admin')}
          backLabel="В панель администратора"
        />
        <button
          className="ops-refresh"
          type="button"
          disabled={overview.isFetching || weekly.isFetching}
          aria-label="Обновить статистику"
          onClick={refresh}
        >
          <ArrowClockwise24Regular />
          <span>Обновить</span>
        </button>
      </div>
      <div
        className="ops-segment finance-tabs"
        data-count={tabs.length}
        role="group"
        aria-label="Раздел статистики"
      >
        {tabs.map(([key, name]) => (
          <button
            type="button"
            key={key}
            aria-pressed={section === key}
            onClick={() => {
              if (section !== key) setParams(key === 'overview' ? {} : { section: key });
            }}
          >
            {name}
          </button>
        ))}
      </div>
      {displayOverview && overview.isError && (
        <p role="alert">Не удалось обновить статистику. Попробуйте ещё раз.</p>
      )}
      {section === 'overview' && stats && (
        <div className="ops-analytics space-y-5">
          {canPay &&
            (weekly.isError ? (
              <p role="alert">Не удалось загрузить оплаты за неделю.</p>
            ) : (
              <WeekSummary data={weekly.data} compact />
            ))}
          <section className="space-y-3">
            <h2 className="text-lg font-semibold">Пользователи сейчас</h2>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {[
                {
                  filter: 'paid',
                  label: 'Платящие',
                  value: subs.paid,
                  subValue: 'Впервые сегодня · ' + subs.first_paid_today,
                },
                { filter: 'trial', label: 'Пробный доступ', value: subs.trial },
                { filter: 'friend', label: 'Друзья', value: subs.friends },
                {
                  filter: 'online',
                  label: 'Онлайн',
                  value: online ?? '—',
                  subValue: online == null ? 'Нет данных' : undefined,
                },
              ].map(({ filter, ...metric }) => {
                const card = (
                  <StatCard
                    key={filter}
                    {...metric}
                    tone={filter === 'paid' ? 'accent' : 'neutral'}
                  />
                );
                return canViewUsers && metric.value !== '—' ? (
                  <Link key={filter} {...backTo(location)} to={'/admin/users?status=' + filter}>
                    {card}
                  </Link>
                ) : (
                  card
                );
              })}
            </div>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-dark-300">
              <span>Подписки с действующим сроком · {subs.active}</span>
              <span>Истёкшие · {subs.expired}</span>
              {canViewUsers && (
                <Link
                  {...backTo(location)}
                  className="text-accent-400"
                  to="/admin/users?status=expiring"
                >
                  Истекают за 7 дней →
                </Link>
              )}
            </div>
          </section>
          {canReport && (
            <section className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-semibold">Рублёвые продажи</h2>
                <div className="flex flex-wrap gap-2">
                  <Link {...backTo(location)} className="ops-return" to="/admin/sales-stats">
                    Отчёт по продажам
                  </Link>
                  <Link {...backTo(location)} className="ops-return" to="/admin/profit">
                    Прибыль и расходы
                  </Link>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <StatCard label="Продажи сегодня" value={rubles(financial.income_today_rubles)} />
                <StatCard
                  label="Выручка подписок за месяц"
                  value={rubles(financial.income_month_rubles)}
                  subValue="По сроку действия"
                />
                <StatCard
                  label="Продажи за всё время"
                  value={rubles(financial.income_total_rubles)}
                />
                <StatCard
                  label="Из них подписки"
                  value={
                    financial.subscription_income_rubles == null
                      ? '—'
                      : rubles(financial.subscription_income_rubles)
                  }
                />
              </div>
              <Suspense fallback={<p role="status">Загружаем график…</p>}>
                <Chart
                  title="Продажи за 14 дней"
                  chartId="finance-sales"
                  valueLabel="Продажи, ₽"
                  height={185}
                  data={stats.revenue_chart.map((r: { date: string; amount_rubles: number }) => ({
                    date: r.date,
                    value: r.amount_rubles,
                  }))}
                />
              </Suspense>
            </section>
          )}
        </div>
      )}
      {section === 'acquisition' && (
        <>
          <AcquisitionStats />
          <Link {...backTo(location)} to="/admin/referral-network" className="ops-return">
            Реферальная сеть
          </Link>
        </>
      )}
      {section === 'retention' && <Retention />}
      {section === 'payments' && <AdminPayments />}
      {section === 'system' && stats && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">Состояние сети</h2>
            <Link {...backTo(location)} className="ops-return" to="/admin/remnawave?tab=nodes">
              Открыть мониторинг
            </Link>
          </div>
          {raw?.remnawave?.healthy !== true ? (
            <p role="alert">Данные мониторинга сейчас недоступны.</p>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <StatCard label="В сети" value={nodes.online} tone="success" />
                <StatCard
                  label="Недоступны"
                  value={nodes.offline}
                  tone={nodes.offline ? 'warning' : 'neutral'}
                />
                <StatCard label="Отключены" value={nodes.disabled} />
                <StatCard label="Сессии на узлах" value={nodes.total_users_online} />
              </div>
              <div className="ops-ledger">
                {nodes.nodes.map(
                  (node: {
                    uuid: string;
                    name: string;
                    is_disabled: boolean;
                    is_connected: boolean;
                    users_online: number;
                  }) => (
                    <div
                      className="flex flex-wrap items-center justify-between gap-2 px-5 py-4"
                      key={node.uuid}
                    >
                      <strong className="break-all">{node.name || 'Без названия'}</strong>
                      <span className="text-sm text-dark-300">
                        {node.is_disabled
                          ? 'Отключён'
                          : node.is_connected
                            ? 'Сессии · ' + node.users_online
                            : 'Недоступен'}
                      </span>
                    </div>
                  ),
                )}
              </div>
            </>
          )}
          {raw?.system?.uptime_seconds != null && (
            <p className="text-sm text-dark-400">
              Время работы сервера · {formatUptime(raw.system.uptime_seconds)}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
