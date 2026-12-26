// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { usePermissionStore } from '@/store/permissions';
import AdminProfit from '@/pages/AdminProfit';
import AdminPayments from '@/pages/AdminPayments';
import AdminDashboard from '@/pages/AdminDashboard';
import { WeekSummary } from './WeekSummary';

const api = vi.hoisted(() => ({
  getJson: vi.fn(),
  getOverview: vi.fn(),
  resetOverview: vi.fn(),
  dashboardStats: vi.fn(),
}));
vi.mock('./api', () => api);
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  usePermissionStore.setState({ permissions: [] });
});

function mount(component: React.ReactNode, path: string, permissions: string[] = []) {
  usePermissionStore.setState({ permissions });
  return render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
        })
      }
    >
      <MemoryRouter initialEntries={[path]}>{component}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const report = {
  summary: { month_revenue_rub: 120, month_net_rub: 100, month_expenses_rub: 20 },
  monthly: [],
  expenses: [{ id: 1, title: 'Хостинг', amount_rub: 20, incurred_on: '2026-08-03' }],
};

describe('Финансовая панель', () => {
  it('переходит из недельной сводки в соответствующую выборку', () => {
    mount(<WeekSummary compact data={{ weekly: [] }} />, '/admin');
    expect(screen.getByRole('link').getAttribute('href')).toBe(
      '/admin/payments?period=week&status=successful&sales_only=1',
    );
  });
  it('не показывает изменение расходов пользователю с правом просмотра', async () => {
    api.getJson.mockResolvedValue(report);
    mount(<AdminProfit />, '/admin/profit?month=2026-08', ['sales_stats:read']);
    expect(await screen.findByText('Хостинг')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Удалить/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Добавить расход/ })).toBeNull();
  });
  it('сохраняет ввод при ошибке и требует подтверждения удаления расхода', async () => {
    api.getJson.mockResolvedValueOnce(report).mockRejectedValueOnce(new Error('offline'));
    mount(<AdminProfit />, '/admin/profit?month=2026-08', ['expenses:manage']);
    fireEvent.click(await screen.findByRole('button', { name: 'Удалить Хостинг' }));
    expect(api.getJson).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Отмена' }));
    const amount = screen.getByLabelText('Сумма, ₽') as HTMLInputElement;
    fireEvent.change(screen.getByLabelText('Название'), { target: { value: 'Сеть' } });
    fireEvent.change(amount, { target: { value: '150,021' } });
    fireEvent.click(screen.getByRole('button', { name: 'Добавить расход' }));
    expect(api.getJson).toHaveBeenCalledTimes(1);
    fireEvent.change(amount, { target: { value: '150,02' } });
    fireEvent.click(screen.getByRole('button', { name: 'Добавить расход' }));
    expect(await screen.findByText(/Сохранение не подтверждено/)).toBeTruthy();
    expect(amount.value).toBe('150,02');
    expect(api.getJson).toHaveBeenCalledTimes(2);
  });
  it('не загружает мониторинг из недоступной вкладки', async () => {
    api.getOverview.mockResolvedValue({});
    api.dashboardStats.mockReturnValue(null);
    mount(<AdminDashboard />, '/admin/dashboard?section=system', ['stats:read']);
    expect(await screen.findByText('Удержание')).toBeTruthy();
    expect(screen.queryByText('Система')).toBeNull();
    expect(screen.queryByText('Платежи')).toBeNull();
    expect(api.getJson).not.toHaveBeenCalled();
  });
  it('объясняет неполную выдачу только в деталях платежа', async () => {
    api.getJson.mockResolvedValue({
      items: [
        {
          id: 17,
          status: 'paid',
          order_id: 'test',
          payment_type: 'yookassa_qr',
          amount_rub: 145,
          tariff_name: 'Стандарт',
          fulfillment_status: 'manual_review',
        },
      ],
      weekly: [],
      total: 1,
      methods: [],
      pages: 1,
      review_count: 1,
    });
    mount(<AdminPayments />, '/admin/payments');
    const product = await screen.findByText('Стандарт');
    expect(product.textContent).toBe('Стандарт');
    expect(screen.queryByText(/Нужна ручная проверка/)).toBeNull();
    const summary = screen.getByText(/#17 ·/);
    const details = summary.closest('details');
    expect(details?.open).toBe(false);
    fireEvent.click(summary);
    expect(details?.open).toBe(true);
    expect(details?.textContent).toContain('Сверьте подписку в профиле');
  });
  it('отдельно запрашивает возвраты и ошибки выдачи и сбрасывает номер страницы', async () => {
    api.getJson.mockResolvedValue({ items: [], weekly: [], total: 0, methods: [], pages: 0 });
    mount(<AdminPayments />, '/admin/payments?page=2&period=all');
    fireEvent.click(await screen.findByRole('button', { name: 'Возвраты' }));
    await waitFor(() =>
      expect(api.getJson).toHaveBeenCalledWith(
        expect.stringContaining('status=refunded&period=all&page=1'),
      ),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Не выдано' }));
    await waitFor(() =>
      expect(api.getJson).toHaveBeenCalledWith(
        expect.stringContaining('status=review&period=all&page=1'),
      ),
    );
  });
});
