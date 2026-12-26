import { getJson } from '@/arcvpn/api';

// ============ Period Params ============

export interface SalesStatsParams {
  days?: number;
  start_date?: string;
  end_date?: string;
}

// ============ Summary ============

export interface SalesSummary {
  total_revenue_kopeks: number;
  topup_kopeks: number;
  active_subscriptions: number;
  active_trials: number;
  new_trials: number;
  new_paid_subscriptions: number;
  trial_to_paid_conversion: number;
  renewals_count: number;
  addon_revenue_kopeks: number;
}

// ============ Trials ============

export interface ProviderBreakdownItem {
  provider: string;
  count: number;
}

export interface DailyTrialItem {
  date: string;
  registrations: number;
  trials: number;
}

export interface TrialsStats {
  total_trials: number;
  total_registrations: number;
  conversion_rate: number;
  by_provider: ProviderBreakdownItem[];
  daily: DailyTrialItem[];
}

// ============ Sales ============

export interface SalesByTariffItem {
  tariff_id: number;
  tariff_name: string;
  count: number;
}

export interface SalesByPeriodItem {
  period_days: number;
  count: number;
}

export interface DailySalesItem {
  date: string;
  count: number;
  revenue_kopeks: number;
}

export interface DailyTariffSalesItem {
  date: string;
  tariff_name: string;
  count: number;
}

export interface SalesStats {
  total_sales: number;
  total_revenue_kopeks: number;
  avg_order_kopeks: number;
  top_tariff_name: string;
  by_tariff: SalesByTariffItem[];
  by_period: SalesByPeriodItem[];
  daily: DailySalesItem[];
  daily_by_tariff: DailyTariffSalesItem[];
}

// ============ Renewals ============

export interface DailyRenewalItem {
  date: string;
  count: number;
}

export interface RenewalsStats {
  total_renewals: number;
  total_revenue_kopeks: number;
  renewal_rate: number;
  daily: DailyRenewalItem[];
}

// ============ Add-ons ============

export interface AddonByPackageItem {
  traffic_gb: number;
  count: number;
}

export interface DailyAddonItem {
  date: string;
  count: number;
  total_gb: number;
}

export interface DailyDeviceItem {
  date: string;
  count: number;
}

export interface AddonsStats {
  total_purchases: number;
  total_gb_purchased: number;
  addon_revenue_kopeks: number;
  device_purchases: number;
  device_revenue_kopeks: number;
  by_package: AddonByPackageItem[];
  daily: DailyAddonItem[];
  daily_devices: DailyDeviceItem[];
}

// ============ Deposits ============

export interface DepositByMethodItem {
  method: string;
  count: number;
  amount_kopeks: number;
}

export interface DailyDepositItem {
  date: string;
  count: number;
  amount_kopeks: number;
}

export interface DailyDepositByMethodItem {
  date: string;
  method: string;
  amount_kopeks: number;
}

export interface DepositsStats {
  total_deposits: number;
  total_amount_kopeks: number;
  avg_deposit_kopeks: number;
  by_method: DepositByMethodItem[];
  daily: DailyDepositItem[];
  daily_by_method: DailyDepositByMethodItem[];
}

export interface GatewaySuccessItem {
  method: string;
  total: number;
  paid: number;
  success_rate: number;
}

export interface PaymentHealth {
  total_attempts: number;
  total_paid: number;
  success_rate: number;
  failed_purchases: number;
  refunds: number;
  by_gateway: GatewaySuccessItem[];
}

// ============ API ============

type RawSale = {
  id: number;
  user_id: number;
  payment_type: string | null;
  operation_type: string | null;
  status: string;
  period_days: number | null;
  created_at: string;
  paid_at: string | null;
  tariff_id: number | null;
  tariff_name: string;
  amount_rub: number;
  addon_kind?: string;
  addon_units?: number;
  addon_lte_gb?: number;
  addon_device_units?: number;
  offer_code?: string;
  sale_day?: string;
  amount_cents?: number;
  amount_stars?: number;
};
type SalesRaw = {
  payments: RawSale[];
  truncated?: boolean;
  first_paid_users?: number;
  active_subscriptions: number;
  trial_stats: {
    total_trials: number;
    converted_trials: number;
    active_trials: number;
    total_registrations: number;
    registered_trial_users: number;
    trial_daily: { date: string; trials: number }[];
    registration_daily: { date: string; registrations: number }[];
    by_provider: ProviderBreakdownItem[];
  };
};
// Tabs and the summary mount together. Share only concurrent reads and release
// the raw payment rows immediately after resolution, including error paths.
const pending = new Map<string, Promise<SalesRaw>>();
async function loadRaw(params: SalesStatsParams): Promise<SalesRaw> {
  const query = new URLSearchParams();
  if (params.days !== undefined) query.set('days', String(params.days));
  if (params.start_date) query.set('start_date', params.start_date);
  if (params.end_date) query.set('end_date', params.end_date);
  const path = '/api/admin/sales-stats?' + query;
  const existing = pending.get(path);
  if (existing) return existing;
  const promise = getJson(path)
    .then((data) => {
      const result = data as SalesRaw;
      if (result.truncated) throw new Error('Для точного отчёта выберите меньший период');
      return result;
    })
    .finally(() => pending.delete(path));
  pending.set(path, promise);
  return promise;
}
const paid = (rows: RawSale[]) =>
  rows.filter(
    (p) =>
      ['paid', 'succeeded'].includes(p.status) &&
      !['trial', 'demo'].includes(p.payment_type || '') &&
      (p.amount_rub > 0 || Number(p.amount_stars) > 0 || Number(p.amount_cents) > 0),
  );
const kopeks = (rows: RawSale[]) =>
  rows.reduce((sum, p) => sum + Math.round((p.amount_rub || 0) * 100), 0);
const day = (p: RawSale) => p.sale_day || String(p.paid_at || p.created_at).slice(0, 10);
const addon = (p: RawSale) => !!p.addon_kind || !!p.operation_type?.startsWith('addon_');
const subscription = (p: RawSale) =>
  p.offer_code !== 'email_paid_trial' &&
  !addon(p) &&
  ['new', 'renew', 'renewal', 'upgrade'].includes(p.operation_type || '');
const renewal = (p: RawSale) => p.operation_type === 'renew' || p.operation_type === 'renewal';
const topup = (p: RawSale) => p.operation_type === 'topup';

function grouped<T>(rows: T[], key: (row: T) => string) {
  const groups = new Map<string, T[]>();
  for (const row of rows) {
    const id = key(row);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id)?.push(row);
  }
  return [...groups];
}

export const salesStatsApi = {
  getSummary: async (params: SalesStatsParams = {}): Promise<SalesSummary> => {
    const raw = await loadRaw(params);
    const successful = paid(raw.payments);
    const sales = successful.filter((p) => !topup(p));
    const trials = raw.trial_stats;
    const newPaid = new Set(
      sales
        .filter((p) => p.operation_type === 'new' && p.offer_code !== 'email_paid_trial')
        .map((p) => p.user_id),
    );
    return {
      total_revenue_kopeks: kopeks(sales),
      topup_kopeks: kopeks(successful.filter(topup)),
      active_subscriptions: raw.active_subscriptions,
      active_trials: trials.active_trials,
      new_trials: trials.total_trials,
      new_paid_subscriptions: raw.first_paid_users ?? newPaid.size,
      trial_to_paid_conversion: trials.total_trials
        ? Math.round((trials.converted_trials / trials.total_trials) * 1000) / 10
        : 0,
      renewals_count: sales.filter(renewal).length,
      addon_revenue_kopeks: kopeks(sales.filter(addon)),
    };
  },

  getTrials: async (params: SalesStatsParams = {}): Promise<TrialsStats> => {
    const stats = (await loadRaw(params)).trial_stats;
    const daily = new Map<string, DailyTrialItem>();
    for (const row of stats.registration_daily)
      daily.set(row.date, { date: row.date, registrations: row.registrations, trials: 0 });
    for (const row of stats.trial_daily) {
      const current = daily.get(row.date) || { date: row.date, registrations: 0, trials: 0 };
      current.trials = row.trials;
      daily.set(row.date, current);
    }
    return {
      total_trials: stats.total_trials,
      total_registrations: stats.total_registrations,
      conversion_rate: stats.total_registrations
        ? Math.round((stats.registered_trial_users / stats.total_registrations) * 1000) / 10
        : 0,
      by_provider: stats.by_provider,
      daily: [...daily.values()].sort((a, b) => a.date.localeCompare(b.date)),
    };
  },

  getSales: async (params: SalesStatsParams = {}): Promise<SalesStats> => {
    const rows = paid((await loadRaw(params)).payments).filter(subscription);
    const by_tariff = grouped(rows, (p) => p.tariff_name)
      .map(([tariff_name, items]) => ({
        tariff_name,
        tariff_id: items[0].tariff_id || 0,
        count: items.length,
      }))
      .sort((a, b) => b.count - a.count);
    const days = grouped(rows, day);
    const rub = rows.filter((p) => p.amount_rub > 0);
    return {
      total_sales: rows.length,
      total_revenue_kopeks: kopeks(rows),
      avg_order_kopeks: rub.length ? Math.round(kopeks(rub) / rub.length) : 0,
      top_tariff_name: by_tariff[0]?.tariff_name || '—',
      by_tariff,
      by_period: grouped(rows, (p) => String(p.period_days || 0)).map(([days, items]) => ({
        period_days: Number(days),
        count: items.length,
      })),
      daily: days.map(([date, items]) => ({
        date,
        count: items.length,
        revenue_kopeks: kopeks(items),
      })),
      daily_by_tariff: days.flatMap(([date, items]) =>
        grouped(items, (p) => p.tariff_name).map(([tariff_name, group]) => ({
          date,
          tariff_name,
          count: group.length,
        })),
      ),
    };
  },

  getRenewals: async (params: SalesStatsParams = {}): Promise<RenewalsStats> => {
    const rows = paid((await loadRaw(params)).payments).filter(subscription);
    const renewals = rows.filter(renewal);
    return {
      total_renewals: renewals.length,
      total_revenue_kopeks: kopeks(renewals),
      renewal_rate: rows.length ? Math.round((renewals.length / rows.length) * 1000) / 10 : 0,
      daily: grouped(renewals, day).map(([date, items]) => ({ date, count: items.length })),
    };
  },

  getAddons: async (params: SalesStatsParams = {}): Promise<AddonsStats> => {
    const rows = paid((await loadRaw(params)).payments).filter(addon);
    const gb = (p: RawSale) =>
      Number(
        p.addon_lte_gb ||
          ((p.addon_kind === 'lte' || p.operation_type === 'addon_lte') && p.addon_units) ||
          0,
      );
    const volume = (items: RawSale[]) => items.reduce((sum, row) => sum + gb(row), 0);
    const traffic = rows.filter((p) => gb(p) > 0);
    const devices = rows.filter(
      (p) =>
        Number(p.addon_device_units) > 0 ||
        p.addon_kind === 'device' ||
        p.operation_type === 'addon_device',
    );
    return {
      total_purchases: rows.length,
      total_gb_purchased: volume(traffic),
      addon_revenue_kopeks: kopeks(rows),
      device_purchases: devices.length,
      device_revenue_kopeks: kopeks(
        devices.filter((p) => !gb(p) && p.operation_type !== 'addon_combined'),
      ),
      by_package: grouped(traffic, (p) => String(gb(p))).map(([size, items]) => ({
        traffic_gb: Number(size),
        count: items.length,
      })),
      daily: grouped(traffic, day).map(([date, items]) => ({
        date,
        count: items.length,
        total_gb: volume(items),
      })),
      daily_devices: grouped(devices, day).map(([date, items]) => ({ date, count: items.length })),
    };
  },

  getDeposits: async (params: SalesStatsParams = {}): Promise<DepositsStats> => {
    const rows = paid((await loadRaw(params)).payments).filter(topup);
    const method = (p: RawSale) => p.payment_type || 'unknown';
    const days = grouped(rows, day);
    const rub = rows.filter((p) => p.amount_rub > 0);
    return {
      total_deposits: rows.length,
      total_amount_kopeks: kopeks(rows),
      avg_deposit_kopeks: rub.length ? Math.round(kopeks(rub) / rub.length) : 0,
      by_method: grouped(rows, method).map(([method, items]) => ({
        method,
        count: items.length,
        amount_kopeks: kopeks(items),
      })),
      daily: days.map(([date, items]) => ({
        date,
        count: items.length,
        amount_kopeks: kopeks(items),
      })),
      daily_by_method: days.flatMap(([date, items]) =>
        grouped(items, method).map(([method, group]) => ({
          date,
          method,
          amount_kopeks: kopeks(group),
        })),
      ),
    };
  },

  getPaymentHealth: async (params: SalesStatsParams = {}): Promise<PaymentHealth> => {
    const rows = (await loadRaw(params)).payments.filter(
      (p) => !['trial', 'demo'].includes(p.payment_type || ''),
    );
    const ok = paid(rows);
    const rate = (n: number, total: number) => (total ? Math.round((n / total) * 1000) / 10 : 0);
    return {
      total_attempts: rows.length,
      total_paid: ok.length,
      success_rate: rate(ok.length, rows.length),
      failed_purchases: rows.filter((p) =>
        ['canceled', 'cancelled', 'failed', 'expired'].includes(p.status),
      ).length,
      refunds: rows.filter((p) => ['refund', 'refunded', 'partially_refunded'].includes(p.status))
        .length,
      by_gateway: grouped(rows, (p) => p.payment_type || 'unknown').map(([method, items]) => {
        const successful = paid(items).length;
        return {
          method,
          total: items.length,
          paid: successful,
          success_rate: rate(successful, items.length),
        };
      }),
    };
  },
};
