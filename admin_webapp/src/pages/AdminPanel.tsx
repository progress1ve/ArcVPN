import { sections } from '@/arcvpn/navigation';
import { WeekSummary } from '@/arcvpn/WeekSummary';
import { adminModuleJson, getJson } from '@/arcvpn/api';
import { useMemo, memo } from 'react';
import { Link } from 'react-router';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { usePermissionStore } from '@/store/permissions';
import { statsApi, type DashboardStats } from '@/api/admin';
import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';
import { useTelegramSDK } from '@/hooks/useTelegramSDK';
import {
  ChartMultiple24Regular,
  Payment24Regular,
  DataTrending24Regular,
  ArrowTrending24Regular,
  Wallet24Regular,
  People24Regular,
  Headset24Regular,
  DocumentText24Regular,
  Send24Regular,
  PeopleTeam24Regular,
  Share24Regular,
  Server24Regular,
  ChevronRight24Regular,
  Timer24Regular,
  PersonAvailable24Regular,
} from '@fluentui/react-icons';
import {
  HistoryIcon,
  MegaphoneIcon,
  SettingsIcon,
  ShieldIcon,
  UserPlusIcon,
} from '@/components/icons';

// Section nav icons (24x24 viewBox)
const icons = {
  'bar-chart': <ChartMultiple24Regular />,
  'credit-card': <Payment24Regular />,
  activity: <DataTrending24Regular />,
  trending: <ArrowTrending24Regular />,
  users: <People24Regular />,
  ticket: <Headset24Regular />,
  wallet: <Wallet24Regular />,
  megaphone: <MegaphoneIcon />,
  send: <Send24Regular />,
  handshake: <PeopleTeam24Regular />,
  network: <Share24Regular />,
  settings: <SettingsIcon />,
  remnawave: <Server24Regular />,
  shield: <ShieldIcon />,
  'user-check': <UserPlusIcon />,
  scroll: <HistoryIcon />,
  'file-text': <DocumentText24Regular />,
} as const;

type AdminSection = {
  id: string;
  title: string;
  items: (typeof sections)[number]['items'][number][];
};

// ─── Helpers ───

function AnimatedStat({ value, suffix }: { value: number; suffix?: string }) {
  const animated = useAnimatedNumber(value);
  return (
    <span>
      {Math.round(animated).toLocaleString()}
      {suffix}
    </span>
  );
}

// ─── Stats Bar ───

interface StatsBarProps {
  waiting?: number;
  reviewCount?: number;
  dashboardStats: DashboardStats | null;
  loading: boolean;
}

const StatsBar = memo(function StatsBar({
  waiting,
  reviewCount,
  dashboardStats,
  loading,
}: StatsBarProps) {
  const { t } = useTranslation();

  const showTickets = usePermissionStore((s) => s.hasPermission('tickets:read'));
  const stats = useMemo(() => {
    const trial = dashboardStats?.subscriptions.trial;
    const paid = dashboardStats?.subscriptions.paid;
    const firstPaidToday = dashboardStats?.subscriptions.first_paid_today ?? 0;

    return [
      {
        icon: <Headset24Regular />,
        label: 'Ждут ответа',
        numericValue: waiting,
        value: '—',
        href: waiting === undefined ? undefined : '/admin/tickets?status=waiting',
      },
      {
        icon: <Payment24Regular />,
        label: 'Не выдано',
        numericValue: reviewCount,
        problem: !!reviewCount,
        value: '—',
        href: reviewCount === undefined ? undefined : '/admin/payments?period=all&status=review',
      },
      {
        icon: <PersonAvailable24Regular />,
        label: t('admin.remnawave.overview.usersOnline', 'Онлайн'),
        href: '/admin/users?status=online',
        numericValue: dashboardStats?.online_users ?? undefined,
        value: '—',
      },
      {
        icon: <Timer24Regular />,
        label: t('admin.panel.statsTrials'),
        numericValue: trial,
        href: '/admin/users?status=trial',
        value: '—',
      },
      {
        icon: <Wallet24Regular />,
        label: t('admin.panel.statsPaid'),
        numericValue: paid,
        href: '/admin/users?status=paid',
        value: '—',
        delta: firstPaidToday > 0 ? `+${firstPaidToday}` : undefined,
      },
      {
        icon: <PeopleTeam24Regular />,
        label: 'Друзья',
        numericValue: dashboardStats?.subscriptions.friends,
        href: '/admin/users?status=friend',
        value: '—',
      },
    ].filter((_, index) => index > 0 || showTickets);
  }, [showTickets, waiting, reviewCount, dashboardStats, t]);

  return (
    <dl className="admin-metrics" aria-busy={loading}>
      {stats.map((stat) => (
        <div key={stat.label} className="admin-metric">
          <dt>
            {stat.icon}
            {stat.href ? <Link to={stat.href}>{stat.label}</Link> : <span>{stat.label}</span>}
          </dt>
          <dd className={stat.problem ? 'text-warning-300' : undefined}>
            {loading ? (
              '…'
            ) : stat.numericValue !== undefined ? (
              <AnimatedStat value={stat.numericValue} />
            ) : (
              stat.value
            )}
            {stat.delta && (
              <small className="text-success-400">
                {stat.delta} {t('admin.panel.statsToday')}
              </small>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
});

function SectionLinks({ section }: { section: AdminSection }) {
  return (
    <section className="admin-section" aria-labelledby={section.id}>
      <h2 id={section.id}>{section.title}</h2>
      <div className="admin-links">
        {section.items.map((item) => (
          <Link to={item.to} key={item.to}>
            <span className="admin-glyph" aria-hidden>
              {icons[item.icon]}
            </span>
            <span>{item.name}</span>
            <ChevronRight24Regular aria-hidden />
          </Link>
        ))}
      </div>
    </section>
  );
}

export default function AdminPanel() {
  const hasPermission = usePermissionStore((state) => state.hasPermission);
  const visibleSections = sections
    .map((section) => ({
      ...section,
      items: section.items.filter((item) => hasPermission(item.permission)),
    }))
    .filter((section) => section.items.length > 0);
  // Keep the two columns independent so groups with fewer links leave no empty rows.
  const columns =
    visibleSections.length === 4
      ? [
          [visibleSections[0], visibleSections[3]],
          [visibleSections[1], visibleSections[2]],
        ]
      : [
          visibleSections.filter((_, i) => i % 2 === 0),
          visibleSections.filter((_, i) => i % 2 === 1),
        ];
  const { t } = useTranslation();
  const { safeAreaInset, contentSafeAreaInset } = useTelegramSDK();

  const safeTop = Math.max(safeAreaInset.top, contentSafeAreaInset.top);
  const safeBottom = Math.max(safeAreaInset.bottom, contentSafeAreaInset.bottom);

  // System info + dashboard stats — polled every 60s via React Query
  // (replaces the manual setInterval + useState + cancelled-flag pattern).
  const waitingQuery = useQuery({
    queryKey: ['ops-waiting'],
    queryFn: () => getJson('/api/admin/support/threads?status=waiting&limit=1'),
    enabled: hasPermission('tickets:read'),
    refetchInterval: 30000,
    retry: false,
  });
  const dashboardStatsQuery = useQuery<DashboardStats>({
    queryKey: ['admin-panel-dashboard-stats'] as const,
    queryFn: () => statsApi.getDashboardStats(),
    enabled: hasPermission('stats:read'),
    refetchInterval: 60_000,
    refetchOnWindowFocus: false,
  });

  const payments = useQuery({
    queryKey: ['ops-overview-payments'],
    queryFn: () => adminModuleJson('/api/admin/payments?summary_only=1', {}),
    enabled: hasPermission('payments:read'),
    refetchInterval: 60_000,
  });
  const reviewCount = payments.data?.review_count ?? undefined;
  const dashboardStats = dashboardStatsQuery.data ?? null;
  // "loading" only counts the very first fetch — once we have any data, render it.
  const loading = dashboardStatsQuery.isLoading;

  return (
    <div
      className="admin-hub"
      style={{
        paddingTop: safeTop > 0 ? safeTop : 'env(safe-area-inset-top, 0px)',
        paddingBottom: safeBottom > 0 ? safeBottom : 'env(safe-area-inset-bottom, 0px)',
      }}
    >
      <div className="ops-heading">
        <h1>{t('admin.panel.title')}</h1>
        {hasPermission('users:read') && (
          <Link className="ops-primary ops-find" to="/admin/users">
            <People24Regular />
            Найти пользователя
          </Link>
        )}
      </div>
      {hasPermission('payments:read') && <WeekSummary data={payments.data} compact />}
      {[dashboardStatsQuery, payments, waitingQuery].some((q) => q.isError) && (
        <div className="ops-heading my-3 text-sm text-dark-300" role="alert">
          Часть сводки не обновилась
          <button
            className="ops-refresh"
            onClick={() =>
              [dashboardStatsQuery, payments, waitingQuery]
                .filter((q) => q.isError)
                .forEach((q) => void q.refetch())
            }
          >
            Повторить
          </button>
        </div>
      )}
      {!hasPermission('stats:read') && hasPermission('tickets:read') && (
        <Link className="ops-primary mb-4" to="/admin/tickets?status=waiting">
          Ждут ответа · {waitingQuery.data?.total ?? '—'}
        </Link>
      )}
      {hasPermission('stats:read') && (
        <StatsBar
          waiting={waitingQuery.data?.total}
          reviewCount={reviewCount}
          dashboardStats={dashboardStats}
          loading={loading}
        />
      )}
      <div className="admin-sections">
        {columns.map((column, i) => (
          <div className="admin-column" key={i}>
            {column.map((section) => (
              <SectionLinks key={section.id} section={section} />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
