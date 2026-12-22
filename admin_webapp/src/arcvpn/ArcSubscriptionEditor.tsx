import { useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { FriendGrant } from './FriendGrant';
import { getJson } from './api';
import { SubscriptionTerm, type Subscription } from './SubscriptionTerm';

const field = 'w-full rounded-lg border border-dark-700 bg-dark-900 px-3 py-2 text-dark-100';
const button =
  'rounded-lg border border-dark-700 bg-dark-800 px-3 py-2 text-sm disabled:opacity-50';

export function ArcSubscriptionEditor({
  id,
  devices,
  quota,
  subscription,
  onSaved,
}: {
  id: string;
  devices: number;
  quota: number;
  subscription: Subscription;
  onSaved: () => Promise<boolean>;
}) {
  const path = `/api/admin/users/${encodeURIComponent(id)}/subscription`;
  const catalog = useQuery({
    queryKey: ['arc-subscription-editor', id],
    queryFn: () => getJson(path),
    retry: false,
  });
  const [gift, setGift] = useState(!subscription.id);
  const [open, setOpen] = useState(false);
  const [tariff, setTariff] = useState('');
  const [deviceLimit, setDeviceLimit] = useState(String(devices));
  const [lteQuota, setLteQuota] = useState(String(quota));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [failed, setFailed] = useState(false);

  if (!catalog.data) return null;
  const tariffs = (catalog.data.tariffs ?? []) as Array<{
    id: number;
    name: string;
    duration_days: number;
    device_limit: number;
    lte_quota_gb: number;
  }>;

  async function save(payload: Record<string, string | number | null>) {
    setBusy(true);
    setMessage('');
    try {
      await getJson(path, { method: 'PATCH', body: JSON.stringify(payload) });
      setFailed(false);
      setMessage('Изменение сохранено.');
      await onSaved();
    } catch {
      setFailed(true);
      setMessage(
        (await onSaved())
          ? 'Операция не подтверждена. Проверьте обновлённые данные.'
          : 'Не удалось подтвердить результат. Обновите страницу для проверки.',
      );
    } finally {
      setBusy(false);
    }
  }

  function saveLimits(event: FormEvent) {
    event.preventDefault();
    void save({
      action: 'set_plan_limits',
      tariff_id: tariff ? Number(tariff) : null,
      device_limit: Number(deviceLimit),
      lte_quota_gb: Number(lteQuota),
    });
  }

  return (
    <div className="mt-3 border-t border-dark-700 pt-3">
      <button
        type="button"
        className={button}
        disabled={busy}
        aria-expanded={open}
        onClick={() => {
          if (!open) {
            setTariff('');
            setDeviceLimit(String(devices));
            setLteQuota(String(quota));
            setMessage('');
          }
          setOpen(!open);
        }}
      >
        Управление подпиской
      </button>
      <div hidden={!open} className="arc-subscription-tools mt-3 space-y-4">
        {subscription.id > 0 && !subscription.disabled && (
          <div className="ops-segment" role="group" aria-label="Управление доступом">
            <button type="button" disabled={busy} aria-pressed={!gift} onClick={() => setGift(false)}>Срок и лимиты</button>
            <button type="button" disabled={busy} aria-pressed={gift} onClick={() => setGift(true)}>Друг</button>
          </div>
        )}
        {!subscription.disabled && (
          <div hidden={!gift}>
            <FriendGrant path={path} subscription={subscription} busy={busy} setBusy={setBusy}
              quota={quota} visible={open && gift} blocked={catalog.data.gift_blocked} onSaved={onSaved} />
          </div>
        )}
        <div hidden={gift && !subscription.disabled}>
        <SubscriptionTerm
          open={open && !gift}
          path={path}
          subscription={subscription}
          busy={busy}
          setBusy={setBusy}
          onSaved={onSaved}
        />
        <details>
          <summary className="cursor-pointer py-2 text-sm font-semibold">Тариф и лимиты</summary>
          <form className="grid items-end gap-3 pt-2 sm:grid-cols-3" onSubmit={saveLimits}>
            <label className="text-sm">
              Тариф
              <select
                className={field}
                value={tariff}
                disabled={busy}
                onChange={(event) => {
                  setTariff(event.target.value);
                  const selected = tariffs.find((item) => String(item.id) === event.target.value);
                  setDeviceLimit(String(selected?.device_limit ?? devices));
                  setLteQuota(String(selected?.lte_quota_gb ?? quota));
                }}
              >
                <option value="">Текущий тариф</option>
                {tariffs.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} · {item.duration_days} дн.
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              Устройств
              <input
                className={field}
                required
                type="number"
                min="1"
                max="100"
                value={deviceLimit}
                disabled={busy}
                onChange={(event) => setDeviceLimit(event.target.value)}
              />
            </label>
            <label className="text-sm">
              Лимит обхода, ГБ
              <input
                className={field}
                required
                type="number"
                min="0"
                max="1000"
                value={lteQuota}
                disabled={busy}
                onChange={(event) => setLteQuota(event.target.value)}
              />
            </label>
            <button type="submit" className={button} disabled={busy}>
              Сохранить тариф и лимиты
            </button>
          </form>
        </details>
        <button
          type="button"
          className={button}
          disabled={busy}
          onClick={() => {
            if (window.confirm('Обнулить использованный трафик обхода этого пользователя?')) {
              void save({ action: 'reset_lte_traffic' });
            }
          }}
        >
          Сбросить расход обхода
        </button>
        {message && (
          <p
            role={failed ? 'alert' : 'status'}
            className={failed ? 'text-error-400' : 'text-success-400'}
          >
            {message}
          </p>
        )}
        </div>
      </div>
    </div>
  );
}
