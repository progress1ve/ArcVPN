import { expect, it, vi } from 'vitest';
import { referralNetworkApi } from './referralNetwork';

vi.mock('@/arcvpn/api', () => ({
  getReferralNetwork: async () => ({
    users: [
      { id: 2, display_name: 'Дочерний', referrer_id: 1, campaign_id: null, personal_spent_kopeks: 500, personal_revenue_kopeks: 0 },
      { id: 1, display_name: 'Иван', username: 'test', campaign_id: 7, referrer_id: 2, personal_spent_kopeks: 100, personal_revenue_kopeks: 20 },
      { id: 3, display_name: 'Другая ветка', campaign_id: 8, referrer_id: null, personal_spent_kopeks: 800, personal_revenue_kopeks: 30 },
    ],
    campaigns: [{ id: 7, name: 'Основная' }, { id: 8, name: 'Другая' }],
    total_subscription_revenue_kopeks: 1400,
    total_earnings_kopeks: 50,
    edges: [{ source: 'campaign_7', target: 'user_1' }, { source: 'campaign_8', target: 'user_3' }],
  }),
}));

it('counts money only within the selected branch even with repeated or cyclic referrals', async () => {
  const graph = await referralNetworkApi.getScopedGraph([
    { type: 'campaign', id: 7, label: 'Основная' },
    { type: 'user', id: 2, label: 'Дочерний' },
  ]);
  expect(graph.total_users).toBe(2);
  expect(graph.total_subscription_revenue_kopeks).toBe(600);
  expect(graph.total_earnings_kopeks).toBe(20);
  expect(graph.edges).toEqual([{ source: 'campaign_7', target: 'user_1' }]);
});

it('resolves campaign attribution and searches Telegram names with @', async () => {
  expect((await referralNetworkApi.getUserDetail(1)).campaign_name).toBe('Основная');
  expect((await referralNetworkApi.search('@TEST')).users.map(u => u.id)).toEqual([1]);
});
