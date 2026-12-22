// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { SubscriptionTerm } from './SubscriptionTerm';
import { getJson } from './api';

vi.mock('./api', () => ({ getJson: vi.fn() }));
const request = vi.mocked(getJson);
const subscription = { id: 8, expiresAt: '2027-01-03 23:40:00', disabled: false };
const props = {
  path: '/test',
  subscription,
  open: true,
  busy: false,
  setBusy: vi.fn(),
  onSaved: async () => true,
};
function button(name: string) {
  return screen.getByRole('button', { name }) as HTMLButtonElement;
}
function click(name: string) {
  fireEvent.click(button(name));
}
function body(index = 0) {
  return JSON.parse(String(request.mock.calls[index][1]?.body));
}
function atNoon() {
  vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-22T09:00:00Z'));
}
afterEach(() => {
  cleanup();
  request.mockReset();
  vi.restoreAllMocks();
});

describe('Изменение срока', () => {
  it('показывает обе даты по Москве и передаёт версию срока', async () => {
    atNoon();
    render(<SubscriptionTerm {...props} />);
    expect(button('Прибавить дни').disabled).toBe(true);
    click('+30');
    expect(screen.getByText('04.01.2027 · 02:40')).toBeTruthy();
    expect(screen.getByText('03.02.2027 · 02:40')).toBeTruthy();
    request.mockResolvedValue({ ok: true, panel_synced: true, expires_at: '2027-02-02 23:40:00' });
    click('Прибавить 30 дней');
    await screen.findByRole('status');
    expect(body()).toEqual({
      action: 'adjust_days',
      days: 30,
      expected_key_id: 8,
      expected_expires_at: subscription.expiresAt,
    });
    expect(button('Прибавить дни').disabled).toBe(true);
  });

  it('не вычитает дни без подтверждения, отдельно показывает замену срока', async () => {
    atNoon();
    render(<SubscriptionTerm {...props} />);
    click('Вычесть');
    click('−30');
    expect(button('Вычесть 30 дней').disabled).toBe(true);
    click('−7');
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    click('Вычесть 7 дней');
    expect(confirm).toHaveBeenCalledOnce();
    expect(request).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    request.mockResolvedValue({ ok: true, panel_synced: true, expires_at: '2026-12-27 23:40:00' });
    click('Вычесть 7 дней');
    await screen.findByRole('status');
    expect(body().days).toBe(-7);
    click('От сегодня');
    click('1');
    expect(screen.getByText('23.12.2026 · 12:00')).toBeTruthy();
    expect(button('Установить на 1 день')).toBeTruthy();
  });

  it('считает от текущего момента после истечения и не прибавляет срок при повторе синхронизации', async () => {
    atNoon();
    const expired = { ...subscription, expiresAt: '2026-09-01 08:00:00' };
    render(<SubscriptionTerm {...props} subscription={expired} />);
    expect(button('Вычесть').disabled).toBe(true);
    click('+30');
    expect(screen.getByText('21.01.2027 · 12:00')).toBeTruthy();
    request.mockRejectedValueOnce({
      data: { error: 'panel_sync_failed', term_saved: true, expires_at: '2027-01-21 09:00:00' },
    });
    click('Прибавить 30 дней');
    await screen.findByRole('alert');
    request.mockResolvedValue({ ok: true, panel_synced: true, expires_at: '2027-01-21 09:00:00' });
    click('Повторить синхронизацию');
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    expect(body(1)).toEqual({
      action: 'sync_term',
      expected_key_id: 8,
      expected_expires_at: '2027-01-21 09:00:00',
    });
    await screen.findByRole('status');
  });

  it('требует повторного ввода, если карточка обновилась после выбора дней', () => {
    atNoon();
    const { rerender } = render(<SubscriptionTerm {...props} />);
    click('+7');
    rerender(
      <SubscriptionTerm
        {...props}
        subscription={{ ...subscription, expiresAt: '2027-02-03 23:40:00' }}
      />,
    );
    expect(button('Прибавить 7 дней').disabled).toBe(true);
    expect(screen.getByText(/Срок уже изменился/)).toBeTruthy();
    click('+7');
    expect(button('Прибавить 7 дней').disabled).toBe(false);
  });
});
