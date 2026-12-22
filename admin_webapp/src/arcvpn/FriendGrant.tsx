import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { getJson, resetOverview } from './api';
import { adminDateParts, adminUtcDate } from './profileFormat';
import type { Subscription } from './SubscriptionTerm';

type Props = {
  path: string;
  subscription: Subscription;
  visible: boolean;
  quota: number;
  blocked?: string;
  busy: boolean;
  setBusy: (value: boolean) => void;
  onSaved: () => Promise<boolean>;
};

const errors: Record<string, string> = {
  paid_access_active: 'Уже есть оплаченный срок. Подарок можно выдать после его окончания.',
  subscription_changed: 'Данные изменились. Проверьте обновлённый срок.',
  subscription_disabled: 'Сначала проверьте причину отключения доступа.',
  user_banned: 'Доступ заблокирован.',
  account_required: 'Для гостевой ссылки используйте раздел гостевых подписок.',
  multiple_subscriptions: 'Сначала проверьте действующие подписки пользователя.',
  identity_unavailable: 'Не удалось подготовить доступ. Проверьте карточку пользователя.',
  admin_forbidden: 'Недостаточно прав.',
};

export function FriendGrant({ path, subscription: sub, visible, blocked, busy, quota, setBusy, onSaved }: Props) {
  const query = useQueryClient();
  const [days, setDays] = useState('30');
  const [devices, setDevices] = useState('5');
  const [gb, setGb] = useState(String(quota));
  const [confirmation, setConfirmation] = useState('');
  const [retry, setRetry] = useState<{ id: number; expiresAt: string } | null>(null);
  const [savedUntil, setSavedUntil] = useState('');
  useEffect(() => {
    if (!visible) setConfirmation('');
  }, [visible]);
  const [result, setResult] = useState('');
  const valid = /^\d+$/.test(days) && Number(days) >= 1 && Number(days) <= 1095
    && /^\d+$/.test(devices) && Number(devices) >= 1 && Number(devices) <= 100
    && /^\d+$/.test(gb) && Number(gb) >= 0 && Number(gb) <= 1000;
  const from = Math.max(Date.now(), adminUtcDate(sub.expiresAt)?.getTime() || 0);
  const until = valid ? adminDateParts(new Date(from + Number(days) * 86400000).toISOString()) : null;
  const version = [sub.id, sub.expiresAt, days, devices, gb].join('/');
  const confirming = confirmation === version;
  async function apply() {
    if (busy || savedUntil || ((!valid || blocked) && !retry)) return;
    if (!confirming && !retry) {
      setConfirmation(version);
      setResult('');
      return;
    }
    setBusy(true);
    setResult('');
    try {
      const response = await getJson(path, { method: 'PATCH', body: JSON.stringify({
        expected_key_id: (retry ?? sub).id, expected_expires_at: (retry ?? sub).expiresAt,
        ...(retry ? { action: 'sync_term' } : { action: 'grant_friend', days: Number(days), device_limit: Number(devices), lte_quota_gb: Number(gb) }),
      }) });
      if (!response.ok || !response.panel_synced || !response.expires_at) throw new Error('unconfirmed');
      setSavedUntil(response.expires_at);
      setResult(retry ? 'Доступ синхронизирован.' : 'Доступ «Друг» выдан.');
      setRetry(null);
    } catch (error) {
      const data = (error as { data?: { error: string; term_saved?: boolean; key_id?: number; expires_at?: string } }).data;
      if (data?.term_saved && data.expires_at) {
        setRetry({ id: data.key_id ?? sub.id, expiresAt: data.expires_at });
      } else if (data?.error === 'subscription_changed') setRetry(null);
      setResult(data?.term_saved
        ? 'Срок и лимит сохранены. Повторите только синхронизацию.'
        : errors[data?.error || ''] || 'Не удалось подтвердить результат. Проверьте текущий срок.');
    } finally {
      setConfirmation('');
      resetOverview();
      await Promise.allSettled([onSaved(), ...[
        'admin-users', 'admin-users-stats', 'admin-panel-dashboard-stats', 'admin-dashboard-stats',
        'admin-dashboard-extended', 'arc-subscription-editor', 'sales-stats',
      ].map((key) => query.invalidateQueries({ queryKey: [key] }))]);
      setBusy(false);
    }
  }

  if (savedUntil && (!sub.expiresAt || sub.expiresAt === savedUntil)) {
    const saved = adminDateParts(savedUntil);
    return <div className="friend-grant">
      <strong role="status">{result}</strong>
      {saved && <p>Доступ до {saved.date} · {saved.time} МСК</p>}
      <button type="button" disabled={busy || sub.expiresAt !== savedUntil}
        onClick={() => { setSavedUntil(''); setResult(''); }}>Настроить ещё</button>
    </div>;
  }
  if (savedUntil) return <p role="status">Срок изменился. Обновите карточку перед новой выдачей.</p>;
  if (blocked && !retry) return <p role="status" className="text-sm text-dark-300">
    {errors[blocked] || 'Выдача временно недоступна. Проверьте подписку.'}
  </p>;
  return (
    <div className="friend-grant">
      <p>Без оплаты и триала. Остаток бесплатных дней сохранится. Статус действует до конца срока или покупки подписки.</p>
      {!retry && <>
        <div className="friend-fields">
          <label>Дней +<input type="number" min={1} max={1095} value={days} disabled={busy}
            onChange={(e) => { setDays(e.target.value); setConfirmation(''); setResult(''); }} /></label>
          <label>Устройств<input type="number" min={1} max={100} value={devices} disabled={busy}
            onChange={(e) => { setDevices(e.target.value); setConfirmation(''); setResult(''); }} /></label>
          <label>Обход, ГБ<input type="number" min={0} max={1000} value={gb} disabled={busy}
            onChange={(e) => { setGb(e.target.value); setConfirmation(''); setResult(''); }} /></label>
        </div>
        <p aria-live="polite">{until ? <>Доступ до <strong>{until.date} · {until.time} МСК</strong></> : 'Укажите 1–1095 дней, 1–100 устройств и 0–1000 ГБ.'}</p>
      </>}
      {result && <p role="status">{result}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="ops-primary" disabled={busy || (!valid && !retry)} onClick={apply}>
          {busy ? 'Сохраняем…' : retry ? 'Повторить синхронизацию' : confirming
            ? `Подтвердить · +${days} дн. · ${devices} устр. · ${gb} ГБ` : 'Выдать доступ «Друг»'}
        </button>
        {confirming && <button type="button" disabled={busy} onClick={() => setConfirmation('')}>Отмена</button>}
      </div>
    </div>
  );
}
