import { describe, expect, it } from 'vitest';
import { dashboardStats } from './api';

describe('ArcVPN dashboard subscription stats', () => {
  it('preserves backend trial and paid counts', () => {
    const result = dashboardStats({
      subscriptions: { total: 12, active: 9, expired: 3, trial: 4, paid: 5 },
      business: { payments: {} },
      financials: {},
      remnawave: { nodes: [] },
    });

    expect(result.subscriptions.trial).toBe(4);
    expect(result.subscriptions.paid).toBe(5);
  });
});

describe('ArcVPN online customers', () => {
  it('uses unique customer presence rather than summed node sessions', () => {
    const result = dashboardStats({
      remnawave: {
        healthy: true,
        online_users: [{}, {}],
        nodes: [{ users_online: 12 }, { users_online: 8 }],
      },
    });
    expect(result.online_users).toBe(2);
  });
  it('distinguishes known zero from unavailable telemetry', () => {
    expect(dashboardStats({ remnawave: { healthy: true, online_users: [] } }).online_users).toBe(0);
    expect(
      dashboardStats({ remnawave: { healthy: false, online_users: [] } }).online_users,
    ).toBeNull();
    expect(dashboardStats({}).online_users).toBeNull();
  });
});

describe('ArcVPN accounting', () => {
  it('preserves explicit zeros and separates total and subscription proceeds', () => {
    const report = dashboardStats({
      subscriptions: { total: 22, active: 12, expired: 0 },
      financials: { lifetime_rub: 253.13, subscriptions_rub: 211.12, month_rub: 65.2 },
    });
    expect(report.subscriptions.expired).toBe(0);
    expect(report.financial).toMatchObject({
      income_total_kopeks: 25313,
      subscription_income_kopeks: 21112,
      income_month_kopeks: 6520,
    });
    expect(report.servers.total_revenue_kopeks).toBeNull();
    expect(
      dashboardStats({ financials: { lifetime_rub: 9 } }).financial.subscription_income_kopeks,
    ).toBeNull();
  });
});
