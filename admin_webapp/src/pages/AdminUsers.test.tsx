// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { usePermissionStore } from '@/store/permissions';
import { ArcSubscriptionEditor } from '@/arcvpn/ArcSubscriptionEditor';
import AdminUsers from './AdminUsers';
import AdminFriendSubscriptions from './AdminFriendSubscriptions';

const calls = vi.hoisted(() => ({ getUsers: vi.fn(), usersStats: vi.fn(), getJson: vi.fn() }));
vi.mock('@/arcvpn/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/arcvpn/api')>()),
  ...calls,
}));
vi.mock('@/hooks/useCurrency', () => ({ useCurrency: () => ({ formatWithCurrency: String }) }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  usePermissionStore.setState({ permissions: [] });
});

const one = {
  id: 1,
  telegram_id: 100,
  first_name: 'Анна',
  username: 'demo_one',
  active: true,
  expires_at: '2027-01-01',
  paid_rub: 120,
};
const guest = {
  id: 2,
  telegram_id: -20,
  first_name: 'Семья',
  friend_subscription_id: 4,
  active: true,
};
function Target() {
  const { state } = useLocation();
  return <p>{state?.backTo}</p>;
}
function mount(path = '/admin/users') {
  calls.getUsers.mockResolvedValue({
    users: [one, guest],
    total: 42,
    presence_source: 'database_fallback',
  });
  calls.usersStats.mockResolvedValue({ total_users: 42, active_users: 2, active_today: null });
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/admin/users" element={<AdminUsers />} />
          <Route path="/admin/users/:id" element={<Target />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Каталог пользователей', () => {
  it('переход к гостю не раскрывает QR без явного выбора и скрывает его при возврате', async () => {
    usePermissionStore.setState({ permissions: ['subscriptions:manage'] });
    calls.getJson.mockResolvedValue({
      subscriptions: [
        {
          id: 4,
          label: 'Тестовая группа',
          state: 'active',
          expires_at: '2099-01-01',
          sub_url: 'https://example.invalid/',
          device_limit: 2,
          lte_quota_gb: 5,
          devices_used: 0,
        },
      ],
    });
    render(
      <MemoryRouter initialEntries={['/admin/friend-subscriptions?guest=4']}>
        <AdminFriendSubscriptions />
      </MemoryRouter>,
    );
    await screen.findByText('Тестовая группа');
    expect(screen.queryByLabelText('QR-код гостевого доступа')).toBeNull();
    fireEvent.click(screen.getByText('QR-код'));
    expect(screen.getByLabelText('QR-код гостевого доступа')).toBeTruthy();
    fireEvent.click(screen.getByText('Все гостевые ссылки'));
    expect(screen.queryByLabelText('QR-код гостевого доступа')).toBeNull();
  });
  it('передаёт поиск из URL, сортировку и позицию возврата при переходе из списка', async () => {
    const path = '/admin/users?status=paid&search=demo_one&page=2&sort=total_spent';
    mount(path);
    const link = await screen.findByText('Анна');
    expect(calls.getUsers).toHaveBeenCalledWith({
      status: 'paid',
      search: 'demo_one',
      offset: 20,
      limit: 20,
      sort_by: 'total_spent',
    });
    expect(screen.queryByText('Не в сети')).toBeNull();
    expect(screen.getAllByText('Онлайн неизвестен')).toHaveLength(2);
    expect(screen.queryByText('Гостевые ссылки')).toBeNull();
    expect(screen.getByText('Семья').closest('a')).toBeNull();
    fireEvent.click(link);
    expect(await screen.findByText(path)).toBeTruthy();
  });

  it('сбрасывает выбор и страницу при смене фильтра, сохраняет доступ к гостю только для менеджера', async () => {
    usePermissionStore.setState({ permissions: ['subscriptions:manage'] });
    mount('/admin/users?page=2');
    expect((await screen.findByText('Семья')).closest('a')?.getAttribute('href')).toBe(
      '/admin/friend-subscriptions?guest=4',
    );
    fireEvent.click(screen.getByLabelText('Вся страница'));
    expect(screen.getByText('Выбрано · 2')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Статус подписки'), { target: { value: 'expiring' } });
    await waitFor(() =>
      expect(calls.getUsers).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'expiring', offset: 0 }),
      ),
    );
    expect(screen.queryByText('Выбрано · 2')).toBeNull();
  });

  it('загружает параметры при раскрытии и передаёт исходные лимиты только после подтверждения', async () => {
    calls.getJson.mockResolvedValue({ tariffs: [] });
    const saved = vi.fn().mockResolvedValue(true);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ArcSubscriptionEditor
          id="100"
          devices={2}
          quota={5}
          tariffId={3}
          subscription={{ id: 1, expiresAt: '2027-01-01', disabled: false }}
          onSaved={saved}
        />
      </QueryClientProvider>,
    );
    expect(calls.getJson).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('Управление подпиской'));
    fireEvent.click(await screen.findByText('Тариф и лимиты'));
    fireEvent.change(screen.getByRole('spinbutton', { name: 'Устройств' }), {
      target: { value: '4' },
    });
    fireEvent.click(screen.getByText('Проверить изменения'));
    expect(calls.getJson).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByText('Подтвердить изменения'));
    await waitFor(() => expect(saved).toHaveBeenCalledTimes(1));
    expect(JSON.parse(calls.getJson.mock.calls[1][1].body)).toEqual({
      action: 'set_plan_limits',
      tariff_id: null,
      device_limit: 4,
      lte_quota_gb: 5,
      expected_limits: { key_id: 1, tariff_id: 3, device_limit: 2, lte_quota_gb: 5 },
    });
  });
});
