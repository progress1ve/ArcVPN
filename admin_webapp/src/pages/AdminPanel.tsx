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
  ChartMultiple24Regular, Payment24Regular, DataTrending24Regular, ArrowTrending24Regular,
  Wallet24Regular, People24Regular, Headset24Regular, DocumentText24Regular, Send24Regular,
  PeopleTeam24Regular, Share24Regular, Server24Regular, AddCircle24Regular,
  ChevronRight24Regular, Timer24Regular, PersonAvailable24Regular,
} from '@fluentui/react-icons';
import {
  ArrowUpIcon,
  BroadcastIcon,
  CabinetIcon,
  ClipboardIcon,
  HistoryIcon,
  LifebuoyIcon,
  LockIcon,
  MailIcon,
  MegaphoneIcon,
  NewsIcon,
  PercentIcon,
  PinIcon,
  SettingsIcon,
  ShieldIcon,
  SparklesIcon,
  SyncIcon,
  TagIcon,
  UserPlusIcon,
  WheelIcon,
  RadarIcon,
} from '@/components/icons';


// Section nav icons (24x24 viewBox)
const icons = {
  'bar-chart': <ChartMultiple24Regular />,
  'credit-card': <Payment24Regular />,
  activity: <DataTrending24Regular />,
  trending: <ArrowTrending24Regular />,
  users: <People24Regular />,
  ticket: <Headset24Regular />,
  'shield-alert': <ShieldIcon />,
  tag: <TagIcon />,
  percent: <PercentIcon />,
  sparkle: <SparklesIcon />,
  wallet: <Wallet24Regular />,
  layout: <CabinetIcon />,
  newspaper: <NewsIcon />,
  megaphone: <MegaphoneIcon />,
  send: <Send24Regular />,
  pin: <PinIcon />,
  'circle-dot': <WheelIcon />,
  handshake: <PeopleTeam24Regular />,
  'arrow-up': <ArrowUpIcon />,
  network: <Share24Regular />,
  radio: <BroadcastIcon />,
  settings: <SettingsIcon />,
  app: <CabinetIcon />,
  server: <AddCircle24Regular />,
  remnawave: <Server24Regular />,
  radar: <RadarIcon />,
  mail: <MailIcon />,
  refresh: <SyncIcon />,
  shield: <ShieldIcon />,
  'user-check': <UserPlusIcon />,
  lifebuoy: <LifebuoyIcon />,
  lock: <LockIcon />,
  scroll: <HistoryIcon />,
  'list-checks': <ClipboardIcon />,
  'file-text': <DocumentText24Regular />,
} as const;

type IconName = keyof typeof icons;

// ─── Section Data ───

interface AdminNavItem {
  name: string;
  icon: IconName;
  to: string;
  permission: string;
}

interface AdminSection {
  id: string;
  titleKey: string;
  items: AdminNavItem[];
}

const sections: AdminSection[] = [
  {
    id: 'analytics',
    titleKey: 'admin.groups.analytics',
    items: [
      {
        name: 'admin.nav.dashboard',
        icon: 'bar-chart',
        to: '/admin/dashboard',
        permission: 'stats:read',
      },
      {
        name: 'admin.nav.payments',
        icon: 'credit-card',
        to: '/admin/payments',
        permission: 'payments:read',
      },
      {
        name: 'admin.nav.trafficUsage',
        icon: 'activity',
        to: '/admin/traffic-usage',
        permission: 'traffic:read',
      },
      {
        name: 'admin.nav.salesStats',
        icon: 'trending',
        to: '/admin/sales-stats',
        permission: 'sales_stats:read',
      },
      {
        name: 'admin.nav.profit',
        icon: 'wallet',
        to: '/admin/profit',
        permission: 'sales_stats:read',
      },
    ],
  },
  {
    id: 'users',
    titleKey: 'admin.groups.users',
    items: [
      { name: 'admin.nav.users', icon: 'users', to: '/admin/users', permission: 'users:read' },
      { name: 'Ответы', icon: 'file-text', to: '/admin/feedback', permission: 'users:read' },
      {
        name: 'admin.nav.bulkActions',
        icon: 'list-checks',
        to: '/admin/bulk-actions',
        permission: 'bulk_actions:read',
      },
      {
        name: 'admin.nav.tickets',
        icon: 'ticket',
        to: '/admin/tickets',
        permission: 'tickets:read',
      },
      {
        name: 'admin.nav.banSystem',
        icon: 'shield-alert',
        to: '/admin/ban-system',
        permission: 'ban_system:read',
      },
    ],
  },
  {
    id: 'tariffs',
    titleKey: 'admin.groups.tariffs',
    items: [
      { name: 'admin.nav.tariffs', icon: 'tag', to: '/admin/tariffs', permission: 'tariffs:read' },
      {
        name: 'admin.nav.coupons',
        icon: 'ticket',
        to: '/admin/coupons',
        permission: 'coupons:read',
      },
      {
        name: 'admin.nav.promoGroups',
        icon: 'percent',
        to: '/admin/promo-groups',
        permission: 'promo_groups:read',
      },
      {
        name: 'admin.nav.promoOffers',
        icon: 'sparkle',
        to: '/admin/promo-offers',
        permission: 'promo_offers:read',
      },
      {
        name: 'admin.nav.paymentMethods',
        icon: 'wallet',
        to: '/admin/payment-methods',
        permission: 'payment_methods:read',
      },
      {
        name: 'admin.nav.landings',
        icon: 'layout',
        to: '/admin/landings',
        permission: 'landings:read',
      },
    ],
  },
  {
    id: 'marketing',
    titleKey: 'admin.groups.marketing',
    items: [
      { name: 'admin.nav.news', icon: 'newspaper', to: '/admin/news', permission: 'news:read' },
      {
        name: 'admin.nav.campaigns',
        icon: 'megaphone',
        to: '/admin/marketing?tab=links',
        permission: 'campaigns:read',
      },
      {
        name: 'admin.nav.broadcasts',
        icon: 'send',
        to: '/admin/broadcasts',
        permission: 'broadcasts:read',
      },
      {
        name: 'admin.nav.pinnedMessages',
        icon: 'pin',
        to: '/admin/pinned-messages',
        permission: 'pinned_messages:read',
      },
      { name: 'admin.nav.wheel', icon: 'circle-dot', to: '/admin/wheel', permission: 'wheel:read' },
      {
        name: 'admin.nav.partners',
        icon: 'handshake',
        to: '/admin/partners',
        permission: 'partners:read',
      },
      {
        // Раньше страница уровней открывалась только из Партнёры → Настройки, и
        // включив многоуровневую схему, админ не находил её в меню вовсе.
        // Пункт показывается всегда, а не при включённой схеме: саму схему
        // переключают с этой же страницы, и условный пункт замкнул бы круг.
        name: 'admin.nav.referralLevels',
        icon: 'trending',
        to: '/admin/partners/referral-levels',
        // Совпадает с правом, которое требуют и маршрут, и все эндпоинты уровней.
        permission: 'partners:settings',
      },
      {
        name: 'admin.nav.withdrawals',
        icon: 'arrow-up',
        to: '/admin/withdrawals',
        permission: 'withdrawals:read',
      },
      {
        name: 'admin.nav.referralNetwork',
        icon: 'network',
        to: '/admin/referral-network',
        permission: 'stats:read',
      },
    ],
  },
  {
    id: 'system',
    titleKey: 'admin.groups.system',
    items: [
      {
        name: 'admin.nav.channelSubscriptions',
        icon: 'radio',
        to: '/admin/channel-subscriptions',
        permission: 'channels:read',
      },
      {
        name: 'admin.nav.settings',
        icon: 'settings',
        to: '/admin/settings',
        permission: 'settings:read',
      },
      {
        // Настройки grace-доступа существуют и на общей странице настроек — там это
        // двенадцать несвязанных строк. Тут они собраны вместе с проверкой конфигурации
        // и состоянием сессий, поэтому и пункт меню отдельный.
        name: 'admin.nav.graceAccess',
        icon: 'lifebuoy',
        to: '/admin/grace-access',
        // То же право, что у страницы настроек и у эндпоинтов раздела.
        permission: 'settings:read',
      },
      { name: 'admin.nav.apps', icon: 'app', to: '/admin/apps', permission: 'apps:read' },
      {
        name: 'admin.nav.remnawave',
        icon: 'remnawave',
        to: '/admin/remnawave',
        permission: 'remnawave:read',
      },
      {
        name: 'Новый сервер',
        icon: 'server',
        to: '/admin/nodes/new',
        permission: 'nodes:preflight',
      },
      {
        name: 'admin.nav.reachability',
        icon: 'radar',
        to: '/admin/reachability',
        permission: 'reachability:read',
      },
      {
        name: 'admin.nav.emailTemplates',
        icon: 'mail',
        to: '/admin/email-templates',
        permission: 'email_templates:read',
      },
      {
        name: 'admin.nav.infoPages',
        icon: 'file-text',
        to: '/admin/info-pages',
        permission: 'info_pages:read',
      },
      {
        name: 'admin.nav.legalPages',
        icon: 'file-text',
        to: '/admin/legal-pages',
        permission: 'info_pages:read',
      },
      {
        name: 'admin.nav.updates',
        icon: 'refresh',
        to: '/admin/updates',
        permission: 'updates:read',
      },
    ],
  },
  {
    id: 'security',
    titleKey: 'admin.groups.security',
    items: [
      { name: 'admin.nav.roles', icon: 'shield', to: '/admin/roles', permission: 'roles:read' },
      {
        name: 'admin.nav.roleAssign',
        icon: 'user-check',
        to: '/admin/roles/assign',
        permission: 'roles:assign',
      },
      { name: 'admin.nav.policies', icon: 'lock', to: '/admin/policies', permission: 'roles:read' },
      {
        name: 'admin.nav.auditLog',
        icon: 'scroll',
        to: '/admin/audit-log',
        permission: 'audit_log:read',
      },
      {
        name: 'admin.nav.systemErrors',
        icon: 'shield',
        to: '/admin/system-errors',
        permission: 'system_errors:read',
      },
    ],
  },
];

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
  buyers?: number;
  dashboardStats: DashboardStats | null;
  loading: boolean;
}

const StatsBar = memo(function StatsBar({ waiting, buyers, dashboardStats, loading }: StatsBarProps) {
  const { t } = useTranslation();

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
        label: 'Покупателей за 7 дн.',
        numericValue: buyers,
        value: '—',
        href: buyers === undefined ? undefined : '/admin/payments?status=successful',
      },
      {
        icon: <PersonAvailable24Regular />,
        label: t('admin.remnawave.overview.usersOnline', 'Онлайн'),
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
    ];
  }, [waiting, buyers, dashboardStats, t]);

  return (
    <dl className="admin-metrics" aria-busy={loading}>
      {stats.map((stat) => (
        <div key={stat.label} className="admin-metric">
          <dt>
            {stat.icon}
            {stat.href ? <Link to={stat.href}>{stat.label}</Link> : <span>{stat.label}</span>}
          </dt>
          <dd>
            {loading ? '…' : stat.numericValue !== undefined ? (
              <AnimatedStat value={stat.numericValue} />
            ) : stat.value}
            {stat.delta && (
              <small className="text-success-400">{stat.delta} {t('admin.panel.statsToday')}</small>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
});

function SectionLinks({ section }: { section: AdminSection }) {
  const { t } = useTranslation();
  return (
    <section className="admin-section" aria-labelledby={section.id}>
      <h2 id={section.id}>{t(section.titleKey)}</h2>
      <div className="admin-links">
        {section.items.map((item) => (
          <Link to={item.to} key={item.to}>
            <span className="admin-glyph" aria-hidden>{icons[item.icon]}</span>
            <span>{t(item.name)}</span>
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
  const columns = visibleSections.length === 4
    ? [[visibleSections[0], visibleSections[3]], [visibleSections[1], visibleSections[2]]]
    : [visibleSections.filter((_, i) => i % 2 === 0), visibleSections.filter((_, i) => i % 2 === 1)];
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
    refetchInterval: 60_000,
    refetchOnWindowFocus: false,
  });

  const payments = useQuery({
    queryKey: ['ops-overview-payments'],
    queryFn: () => adminModuleJson('/api/admin/payments?summary_only=1', {}),
    enabled: hasPermission('payments:read'),
    refetchInterval: 60_000,
  });
  const buyers = payments.data?.weekly?.find((week: { previous: number }) => !week.previous)?.buyers;
  const dashboardStats = dashboardStatsQuery.data ?? null;
  // "loading" only counts the very first fetch — once we have any data, render it.
  const loading = dashboardStatsQuery.isLoading;

  return (
    <div className="admin-hub" style={{
      paddingTop: safeTop > 0 ? safeTop : 'env(safe-area-inset-top, 0px)',
      paddingBottom: safeBottom > 0 ? safeBottom : 'env(safe-area-inset-bottom, 0px)',
    }}>
      <div className="ops-heading">
        <h1>{t('admin.panel.title')}</h1>
        {hasPermission('users:read') && <Link className="ops-primary ops-find" to="/admin/users"><People24Regular />Найти пользователя</Link>}
      </div>
      <WeekSummary data={payments.data} compact />
      <StatsBar waiting={waitingQuery.data?.total} buyers={payments.data?.weekly ? buyers ?? 0 : undefined} dashboardStats={dashboardStats} loading={loading} />
      <div className="admin-sections">
        {columns.map((column, i) => (
          <div className="admin-column" key={i}>
            {column.map((section) => <SectionLinks key={section.id} section={section} />)}
          </div>
        ))}
      </div>
    </div>
  );
}
