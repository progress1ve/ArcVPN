import { describe, expect, it, vi } from 'vitest';
import { getJson } from './api';
import { salesStatsApi } from '../api/adminSalesStats';

vi.mock('./api', () => ({ getJson: vi.fn() }));

const base = {
  status: 'paid',
  user_id: 1,
  sale_day: '2026-12-22',
  payment_type: 'yookassa_qr',
  amount_rub: 10,
};
const mockReport = {
  payments: [
    { ...base, operation_type: 'renew', status: 'succeeded' },
    { ...base, operation_type: 'new' },
    { ...base, operation_type: 'addon_combined', addon_device_units: 1, addon_lte_gb: 15 },
    { ...base, operation_type: 'addon_device', addon_kind: 'device', addon_units: 2 },
    { ...base, operation_type: 'addon_lte', addon_kind: 'lte', addon_units: 5, status: 'pending' },
    { ...base, operation_type: 'topup' },
    { ...base, operation_type: 'topup' },
    { ...base, operation_type: 'new', status: 'cancelled' },
  ],
  trial_stats: { total_trials: 0 },
};

describe('Отчёт по продажам', () => {
  it('считает по типам операций, без повторного учёта пополнений и комбинированных докупок', async () => {
    vi.mocked(getJson).mockResolvedValue(mockReport);
    expect(await salesStatsApi.getSummary()).toMatchObject({
      total_revenue_kopeks: 4000,
      topup_kopeks: 2000,
      renewals_count: 1,
      addon_revenue_kopeks: 2000,
    });
    expect(await salesStatsApi.getRenewals()).toMatchObject({
      total_renewals: 1,
      renewal_rate: 50,
    });
    expect(await salesStatsApi.getAddons()).toMatchObject({
      total_purchases: 2,
      total_gb_purchased: 15,
      device_purchases: 2,
      device_revenue_kopeks: 1000,
    });
    expect((await salesStatsApi.getDeposits()).daily).toEqual([
      { date: base.sale_day, count: 2, amount_kopeks: 2000 },
    ]);
    expect((await salesStatsApi.getPaymentHealth()).failed_purchases).toEqual(1);
  });

  it('не показывает неполную выборку как точный итог', async () => {
    vi.mocked(getJson).mockResolvedValueOnce({ ...mockReport, truncated: true });
    await expect(salesStatsApi.getSummary()).rejects.toThrow('меньший период');
  });

  it('использует первую покупку по всей истории и не смешивает возврат со сбоем', async () => {
    vi.mocked(getJson)
      .mockClear()
      .mockResolvedValueOnce({
        ...mockReport,
        first_paid_users: 0,
        payments: [...mockReport.payments, { ...base, status: 'refunded' }],
      });
    const [summary, health] = await Promise.all([
      salesStatsApi.getSummary({ days: 7 }),
      salesStatsApi.getPaymentHealth({ days: 7 }),
    ]);
    expect(getJson).toHaveBeenCalledTimes(1);
    expect(summary.new_paid_subscriptions).toEqual(0);
    expect(health).toMatchObject({ refunds: 1, failed_purchases: 1 });
  });
});
