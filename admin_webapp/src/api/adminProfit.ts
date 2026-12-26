import { getJson } from '@/arcvpn/api';

export interface ProfitExpense {
  id: number;
  title: string;
  category: string;
  amount_rub: number;
  incurred_on: string;
  recurring_monthly: boolean;
  note?: string | null;
}

export interface ProfitMonth {
  month: string;
  recognized_revenue_rub: number;
  expenses_rub: number;
  net_profit_rub: number;
}

export interface ProfitReport {
  expenses: ProfitExpense[];
  page: number;
  pages: number;
  total: number;
  summary: {
    month: string;
    month_revenue_rub: number;
    month_expenses_rub: number;
    month_net_rub: number;
  };
  monthly: ProfitMonth[];
}

export const adminProfitApi = {
  get: async (month: string, page = 1, scope = 'all'): Promise<ProfitReport> => {
    const params = new URLSearchParams({ month, page: String(page), scope });
    return getJson('/api/admin/expenses?' + params) as Promise<ProfitReport>;
  },
  create: async (expense: Omit<ProfitExpense, 'id'>): Promise<void> => {
    await getJson('/api/admin/expenses', { method: 'POST', body: JSON.stringify(expense) });
  },
  remove: async (id: number): Promise<void> => {
    await getJson('/api/admin/expenses/' + id, { method: 'DELETE' });
  },
};
