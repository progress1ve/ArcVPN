// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { usePermissionStore } from '@/store/permissions';
import ArcSupport from './ArcSupport';
import ArcMarketing from './ArcMarketing';
import ArcBroadcasts from './ArcBroadcasts';
import ArcPartners from './ArcPartners';

const calls = vi.hoisted(() => ({
  getJson: vi.fn(), access: vi.fn(), getMarketing: vi.fn(), resetReferralNetwork: vi.fn(),
  updateMarketingCampaign: vi.fn(), updateMarketingPromocode: vi.fn(), adminFetch: vi.fn(),
  notify: { success: vi.fn(), error: vi.fn() },
}));
vi.mock('./api', () => calls);
vi.mock('@/arcvpn/adminFetch', () => calls);
vi.mock('@/platform/hooks/useNotify', () => ({ useNotify: () => calls.notify }));
vi.mock('@/components/admin', () => ({ AdminBackButton: () => null }));

afterEach(() => {
  cleanup();
  usePermissionStore.getState().reset();
  vi.resetAllMocks();
});

function Location() {
  const { pathname, search } = useLocation();
  return <output data-testid="location">{pathname + search}</output>;
}

function mount(path: string, permissions: string[] = []) {
  usePermissionStore.setState({ permissions, isLoaded: true });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/admin/tickets/:ticketId?" element={<ArcSupport />} />
          <Route path="/admin/marketing" element={<ArcMarketing />} />
          <Route path="/admin/broadcasts" element={<ArcBroadcasts />} />
          <Route path="/admin/partners" element={<ArcPartners />} />
        </Routes>
        <Location />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

it('retains the ticket queue across a mobile round trip and preserves a rejected reply', async () => {
  const thread = { id: 8, username: 'test', first_name: 'Тест', telegram_id: 50, status: 'open' };
  calls.getJson.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === 'POST') throw { data: { error: 'support_reply_changed' } };
    if (path.includes('?')) return { threads: [thread], total: 26 };
    return { thread, messages: [], revision: 124 };
  });
  mount('/admin/tickets?search=%40test&status=open&order=created&cursor=25', ['tickets:reply']);
  const link = await screen.findByText('Открыть диалог');
  expect(calls.getJson.mock.calls[0][0]).toContain('status=open&order=created&q=test&cursor=25');
  fireEvent.click(link);
  const input = (await screen.findByLabelText('Ответ менеджера')) as HTMLTextAreaElement;
  expect(document.querySelector('a[href="/admin/users/50"]')).toBeNull();
  fireEvent.change(input, { target: { value: 'Сохрани текст' } });
  fireEvent.click(screen.getByLabelText('Отправить ответ'));
  expect((await screen.findByRole('alert')).textContent).toContain('Переписка изменилась');
  expect(calls.getJson).toHaveBeenCalledWith('/api/admin/support/threads/8', {
    method: 'POST', body: JSON.stringify({ body: 'Сохрани текст', revision: 124 }),
  });
  expect(input.value).toBe('Сохрани текст');
  fireEvent.click(screen.getByLabelText('К списку обращений'));
  expect(screen.getByTestId('location').textContent).toBe('/admin/tickets?search=%40test&status=open&order=created&cursor=25');
});

it('shows actual availability of discount codes and hides mutations for a viewer', async () => {
  calls.getMarketing.mockResolvedValue({
    promocodes: ['EXPIRED', 'USED', 'READY'].map((code, id) => ({
      id, code, max_uses: 5, used_count: id === 1 ? 5 : 1, discount_type: 'fixed', discount_rub: 10,
      expires_at: id === 0 ? '2000-01-01' : '2099-01-01', is_active: 1,
    })),
  });
  mount('/admin/marketing?tab=promocodes');
  expect(await screen.findByText('READY')).toBeTruthy();
  expect(screen.queryByText('Создать промокод')).toBeNull();
  expect(screen.queryByText('Выключить')).toBeNull();
  fireEvent.change(screen.getByLabelText('Статус'), { target: { value: 'exhausted' } });
  expect(screen.getByText('USED')).toBeTruthy();
  expect(screen.queryByText('READY')).toBeNull();
  expect(screen.queryByText('EXPIRED')).toBeNull();
  expect(screen.getByTestId('location').textContent).toContain('status=exhausted');
});

it('requires a review if another operator replied while the draft was open', async () => {
  let revision = 50;
  const thread = { id: 8, username: 'test', telegram_id: 50, status: 'open' };
  calls.getJson.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      revision++;
      throw { data: { error: 'support_reply_changed' } };
    }
    if (path.includes('?')) return { threads: [thread], total: 1 };
    return { thread, messages: [], revision };
  });
  mount('/admin/tickets/8', ['tickets:reply']);
  const box = await screen.findByLabelText('Ответ менеджера');
  fireEvent.change(box, { target: { value: 'Сохрани текст' } });
  const send = screen.getByLabelText('Отправить ответ') as HTMLButtonElement;
  fireEvent.click(send);
  const confirm = await screen.findByText('Я проверил');
  expect(send.disabled).toBe(true);
  fireEvent.click(confirm);
  expect(send.disabled).toBe(false);
  expect(calls.getJson.mock.calls.filter(([,init]) => init?.method === 'POST')).toHaveLength(1);
});

it('reports failed campaign changes and does not fabricate conversion when no one registered', async () => {
  calls.getMarketing.mockResolvedValue({ campaigns: [
    { id: 1, name: 'Тест', code: 'test', arrivals: 0, paying_users: 0, conversion_percent: 0, is_active: 1 },
  ] });
  calls.updateMarketingCampaign.mockRejectedValue(new Error('offline'));
  mount('/admin/marketing', ['campaigns:manage']);
  expect(await screen.findByText('Регистрации')).toBeTruthy();
  expect(screen.getByText('Конверсия').parentElement?.textContent).toContain('—');
  fireEvent.click(screen.getByText('Выключить'));
  await waitFor(() => expect(calls.notify.error).toHaveBeenCalledOnce());
  expect(calls.updateMarketingCampaign).toHaveBeenCalledWith(1, { is_active: false });
  expect(screen.getByText('Активна')).toBeTruthy();
});

it('never selects and excludes the same broadcast recipient', async () => {
  mount('/admin/broadcasts');
  fireEvent.click(await screen.findByText('Создать рассылку'));
  fireEvent.change(screen.getByLabelText('Группа пользователей'), { target: { value: 'selected' } });
  const include = (await screen.findAllByLabelText('Выбрать'))[0] as HTMLInputElement;
  const exclude = screen.getAllByLabelText('Исключить')[0] as HTMLInputElement;
  fireEvent.click(include);
  expect(include.checked).toBe(true);
  fireEvent.click(exclude);
  expect(exclude.checked).toBe(true);
  expect(include.checked).toBe(false);
  expect(calls.adminFetch).not.toHaveBeenCalled();
});

it('resets the ledger draft and password when a different partner is selected', async () => {
  const partners = [{ id: 1, name: 'Альфа', login: 'alpha' }, { id: 2, name: 'Бета', login: 'beta' }];
  calls.adminFetch.mockImplementation(async (path: string) => ({
    ok: true, json: async () => path.endsWith('partners') ? { partners, sources: { campaigns: [], referrals: [], assigned: [] } }
      : { partner: { ...partners[path.includes('/1?') ? 0 : 1], rate_bps: 1000 }, sources: [], balance: {},
          purchases: [], clients: [], history: [], journal: [], page: 1, has_more: {} },
  }));
  mount('/admin/partners');
  fireEvent.click(await screen.findByText('Альфа'));
  fireEvent.change(await screen.findByLabelText('Сумма, ₽'), { target: { value: '77' } });
  fireEvent.change(screen.getByLabelText('Новый пароль'), { target: { value: 'synthetic-only' } });
  fireEvent.click(screen.getByText('Бета'));
  expect(((await screen.findByLabelText('Сумма, ₽')) as HTMLInputElement).value).toBe('');
  expect((screen.getByLabelText('Новый пароль') as HTMLInputElement).value).toBe('');
  expect(calls.adminFetch.mock.calls.some(([,init]) => init.method)).toBe(false);
});
