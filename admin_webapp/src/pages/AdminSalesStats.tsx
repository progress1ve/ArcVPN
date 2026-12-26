import './adminFinance.css';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';

import type { SalesStatsParams } from '../api/adminSalesStats';
import { salesStatsApi } from '../api/adminSalesStats';
import { SALES_STATS } from '../constants/salesStats';
import { useCurrency } from '../hooks/useCurrency';
import { Link, useLocation, useSearchParams } from 'react-router';
import { periodDates } from '@/components/admin/PeriodPicker';
import { usePermissionStore } from '@/store/permissions';
import { AdminBackButton, backTo } from '../components/admin/AdminBackButton';
import {
  BanknotesIcon,
  GiftIcon,
  PercentIcon,
  PlusIcon,
  RepeatIcon,
  RocketIcon,
  SparklesIcon,
  TicketIcon,
  WalletIcon,
} from '../components/icons';
import { StatCard } from '../components/stats';
import {
  AddonsTab,
  DepositsTab,
  PaymentHealthTab,
  RenewalsTab,
  SalesTab,
  TrialsTab,
} from '../components/sales-stats';

type TabId = 'trials' | 'sales' | 'renewals' | 'addons' | 'deposits' | 'payment';

type Delta = { percent: number; trend: 'up' | 'down' | 'stable' };

/** Same-length window immediately before the selected one, for period-over-period
 * deltas. Returns null for "all time" — nothing meaningful to compare against. */
function getPreviousPeriodParams(period: {
  days?: number;
  startDate?: string;
  endDate?: string;
}): SalesStatsParams | null {
  if (period.startDate && period.endDate) {
    const datesOnly = period.startDate.length === 10 && period.endDate.length === 10;
    const start = new Date(period.startDate).getTime();
    const length = new Date(period.endDate).getTime() - start + (datesOnly ? 86_400_000 : 0);
    if (datesOnly)
      return {
        start_date: new Date(start - length).toISOString().slice(0, 10),
        end_date: new Date(start - 86_400_000).toISOString().slice(0, 10),
      };
    return {
      start_date: new Date(start - length).toISOString(),
      end_date: new Date(start).toISOString(),
    };
  }
  if (period.days !== undefined && period.days > 0) {
    const dayMs = 86_400_000;
    const now = Date.now();
    return {
      start_date: new Date(now - 2 * period.days * dayMs).toISOString(),
      end_date: new Date(now - period.days * dayMs).toISOString(),
    };
  }
  return null;
}

function computeDelta(current: number, previous: number): Delta | null {
  if (previous === 0) return null;
  const percent = Math.round(((current - previous) / previous) * 1000) / 10;
  return { percent, trend: percent > 0 ? 'up' : percent < 0 ? 'down' : 'stable' };
}

export default function AdminSalesStats() {
  const { t } = useTranslation();
  const { formatWithCurrency } = useCurrency();

  const [search, setSearch] = useSearchParams();
  const location = useLocation();
  const canReadPayments = usePermissionStore((s) => s.hasPermission('payments:read'));
  const tab = search.get('tab') as TabId;
  const activeTab = ['trials', 'sales', 'renewals', 'addons', 'deposits', 'payment'].includes(tab)
    ? tab
    : 'trials';
  const ranges = {
    month: 'Этот месяц',
    week: '7 дней',
    '30days': '30 дней',
    quarter: '90 дней',
    all: 'Всё время',
    custom: 'Свои даты',
  };
  const selection = search.get('period') as keyof typeof ranges;
  const range = Object.keys(ranges).includes(selection) ? selection : 'month';
  const setRange = (period: string) =>
    setSearch({ tab: activeTab, period }, { replace: true, state: location.state });
  const update = (key: string, value: string) => {
    const next = new URLSearchParams(search);
    next.set(key, value);
    setSearch(next, { replace: true, state: location.state });
  };
  const dates = periodDates(range === 'quarter' ? 'today' : range);
  const from =
    range === 'custom'
      ? search.get('date_from') || ''
      : range === 'quarter'
        ? new Date(Date.parse(dates.to) - 89 * 86400000).toISOString().slice(0, 10)
        : dates.from;
  const to = range === 'custom' ? search.get('date_to') || '' : dates.to;
  const period = useMemo(
    () =>
      range === 'all'
        ? { days: 0, startDate: undefined, endDate: undefined }
        : { startDate: from, endDate: to, days: undefined },
    [range, from, to],
  );
  const ledger = new URLSearchParams(
    range === 'all' ? { period: 'all' } : { period: 'custom', date_from: from, date_to: to },
  );

  const params: SalesStatsParams = useMemo(
    () => ({
      days: period.days,
      start_date: period.startDate,
      end_date: period.endDate,
    }),
    [period.days, period.startDate, period.endDate],
  );

  const isValidPeriod =
    range === 'all' ||
    (!!from &&
      !!to &&
      from <= to &&
      Number.isFinite(Date.parse(from)) &&
      Number.isFinite(Date.parse(to)));

  const {
    data: summary,
    isLoading: summaryLoading,
    isError: summaryError,
    error: summaryFailure,
  } = useQuery({
    queryKey: ['sales-stats', 'summary', params],
    queryFn: () => salesStatsApi.getSummary(params),
    staleTime: SALES_STATS.STALE_TIME,
    enabled: isValidPeriod,
  });

  const prevParams = useMemo(
    () => (isValidPeriod ? getPreviousPeriodParams(period) : null),
    [period, isValidPeriod],
  );
  const { data: prevSummary } = useQuery({
    queryKey: ['sales-stats', 'summary', prevParams],
    queryFn: () => salesStatsApi.getSummary(prevParams as SalesStatsParams),
    staleTime: SALES_STATS.STALE_TIME,
    enabled: isValidPeriod && prevParams !== null,
  });

  const deltas = useMemo(() => {
    if (!summary || !prevSummary) return null;
    return {
      revenue: computeDelta(summary.total_revenue_kopeks, prevSummary.total_revenue_kopeks),
      newTrials: computeDelta(summary.new_trials, prevSummary.new_trials),
      newPaid: computeDelta(summary.new_paid_subscriptions, prevSummary.new_paid_subscriptions),
      renewals: computeDelta(summary.renewals_count, prevSummary.renewals_count),
      addonRevenue: computeDelta(summary.addon_revenue_kopeks, prevSummary.addon_revenue_kopeks),
      manualTopup: computeDelta(summary.topup_kopeks, prevSummary.topup_kopeks),
    };
  }, [summary, prevSummary]);

  const tabs: { id: TabId; label: string }[] = [
    { id: 'trials', label: t('admin.salesStats.tabs.trials') },
    { id: 'sales', label: t('admin.salesStats.tabs.sales') },
    { id: 'renewals', label: t('admin.salesStats.tabs.renewals') },
    { id: 'addons', label: t('admin.salesStats.tabs.addons') },
    { id: 'deposits', label: t('admin.salesStats.tabs.deposits') },
    { id: 'payment', label: t('admin.salesStats.tabs.payment') },
  ];

  return (
    <div className="finance-page animate-fade-in space-y-4 overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-3">
        <AdminBackButton />
        <div>
          <h1 className="text-xl font-bold text-dark-100 sm:text-2xl">
            {t('admin.salesStats.title')}
          </h1>
          <p className="text-sm text-dark-400">{t('admin.salesStats.subtitle')}</p>
        </div>
      </div>

      {/* Period selector */}
      <div
        className="ops-segment finance-tabs"
        data-count={6}
        role="group"
        aria-label="Период отчёта"
      >
        {Object.entries(ranges).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={range === key}
            onClick={() => setRange(key)}
          >
            {label}
          </button>
        ))}
      </div>
      {range === 'custom' && (
        <div className="ops-dates">
          <label>
            С
            <input
              type="date"
              value={from}
              max={to}
              onChange={(e) => update('date_from', e.target.value)}
            />
          </label>
          <label>
            По
            <input
              type="date"
              value={to}
              min={from}
              onChange={(e) => update('date_to', e.target.value)}
            />
          </label>
        </div>
      )}
      {!isValidPeriod ? (
        <p role="status">{from && to ? 'Проверьте порядок дат.' : 'Укажите обе даты.'}</p>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-dark-400">
          <span>
            {range === 'all'
              ? 'Всё время'
              : [from, to].map((v) => v.split('-').reverse().join('.')).join(' — ')}{' '}
            · МСК
          </span>
          {canReadPayments && (
            <Link {...backTo(location)} className="ops-return" to={'/admin/payments?' + ledger}>
              Платежи за период
            </Link>
          )}
        </div>
      )}

      {/* Summary cards */}
      {summaryError && (
        <div role="alert" className="rounded-xl bg-error-500/10 px-4 py-3 text-sm text-error-400">
          {summaryFailure?.message === 'Для точного отчёта выберите меньший период'
            ? summaryFailure.message
            : t('admin.salesStats.loadError')}
        </div>
      )}
      {isValidPeriod && !summaryError && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 max-sm:[&>*:last-child:nth-child(odd)]:col-span-2">
            <StatCard
              label="Продажи в рублях"
              value={
                summaryLoading
                  ? '...'
                  : formatWithCurrency(
                      (summary?.total_revenue_kopeks ?? 0) / SALES_STATS.KOPEKS_DIVISOR,
                      2,
                    )
              }
              icon={<BanknotesIcon className="h-5 w-5" />}
              tone="success"
              delta={deltas?.revenue}
            />
            <StatCard
              label="Действующие подписки сейчас"
              value={summaryLoading ? '...' : (summary?.active_subscriptions ?? 0)}
              icon={<TicketIcon className="h-5 w-5" />}
              tone="accent"
            />
            <StatCard
              label="Впервые оплатили подписку"
              value={summaryLoading ? '...' : (summary?.new_paid_subscriptions ?? 0)}
              icon={<RocketIcon className="h-5 w-5" />}
              tone="success"
              delta={deltas?.newPaid}
            />
            <StatCard
              label="Активные триалы сейчас"
              value={summaryLoading ? '...' : (summary?.active_trials ?? 0)}
              icon={<GiftIcon className="h-5 w-5" />}
              tone="neutral"
            />
            <StatCard
              label={t('admin.salesStats.summary.newTrials')}
              value={summaryLoading ? '...' : (summary?.new_trials ?? 0)}
              icon={<SparklesIcon className="h-5 w-5" />}
              tone="accent"
              delta={deltas?.newTrials}
            />
            <StatCard
              label={t('admin.salesStats.summary.conversion')}
              value={summaryLoading ? '...' : `${summary?.trial_to_paid_conversion ?? 0}%`}
              icon={<PercentIcon className="h-5 w-5" />}
              tone="warning"
            />
            <StatCard
              label={t('admin.salesStats.summary.renewals')}
              value={summaryLoading ? '...' : (summary?.renewals_count ?? 0)}
              icon={<RepeatIcon className="h-5 w-5" />}
              tone="success"
              delta={deltas?.renewals}
            />
            <StatCard
              label={t('admin.salesStats.summary.addonRevenue')}
              value={
                summaryLoading
                  ? '...'
                  : formatWithCurrency(
                      (summary?.addon_revenue_kopeks ?? 0) / SALES_STATS.KOPEKS_DIVISOR,
                      2,
                    )
              }
              icon={<PlusIcon className="h-5 w-5" />}
              tone="accent"
              delta={deltas?.addonRevenue}
            />
            <StatCard
              label="Пополнения баланса"
              value={
                summaryLoading
                  ? '...'
                  : formatWithCurrency((summary?.topup_kopeks ?? 0) / SALES_STATS.KOPEKS_DIVISOR, 2)
              }
              icon={<WalletIcon className="h-5 w-5" />}
              tone="warning"
              delta={deltas?.manualTopup}
            />
          </div>

          <p className="text-sm text-dark-400">
            Денежные показатели учитывают рублёвые операции. Пополнения показаны отдельно.
            {deltas && ' Изменения рассчитаны к предыдущему периоду той же длины.'}
          </p>
        </>
      )}

      {/* Tabs */}
      <div
        className="scrollbar-hide flex gap-1 overflow-x-auto rounded-xl bg-dark-800/30 p-1"
        role="tablist"
      >
        {tabs.map((tab) => (
          <button
            key={tab.id}
            id={`tab-${tab.id}`}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            aria-controls={`panel-${tab.id}`}
            onClick={() => update('tab', tab.id)}
            className={`shrink-0 whitespace-nowrap rounded-lg px-3 py-2.5 text-xs font-medium transition-colors sm:text-sm ${
              activeTab === tab.id
                ? 'bg-dark-700/60 text-dark-100'
                : 'text-dark-400 hover:text-dark-300'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      {isValidPeriod && !summaryError && (
        <div
          key={ledger.toString()}
          role="tabpanel"
          id={`panel-${activeTab}`}
          aria-labelledby={`tab-${activeTab}`}
        >
          {activeTab === 'trials' && <TrialsTab params={params} />}
          {activeTab === 'sales' && <SalesTab params={params} />}
          {activeTab === 'renewals' && <RenewalsTab params={params} />}
          {activeTab === 'addons' && <AddonsTab params={params} />}
          {activeTab === 'deposits' && <DepositsTab params={params} />}
          {activeTab === 'payment' && (
            <>
              {canReadPayments && (
                <div className="mb-3 flex flex-wrap gap-2">
                  <Link
                    {...backTo(location)}
                    className="ops-return"
                    to={'/admin/payments?' + ledger + '&status=closed'}
                  >
                    Не прошли
                  </Link>
                  <Link
                    {...backTo(location)}
                    className="ops-return"
                    to={'/admin/payments?' + ledger + '&status=refunded'}
                  >
                    Возвраты
                  </Link>
                  <Link
                    {...backTo(location)}
                    className="ops-return"
                    to={'/admin/payments?' + ledger + '&status=review'}
                  >
                    Ошибки выдачи
                  </Link>
                </div>
              )}
              <PaymentHealthTab params={params} />
            </>
          )}
        </div>
      )}
    </div>
  );
}
