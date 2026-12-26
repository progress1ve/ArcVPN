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
  tariffId = null,
  quota,
  subscription,
  onSaved,
}: {
  id: string;
  devices: number;
  tariffId?: number | null;
  quota: number;
  subscription: Subscription;
  onSaved: () => Promise<boolean>;
}) {
  const path = `/api/admin/users/${encodeURIComponent(id)}/subscription`;
  const [open, setOpen] = useState(false);
  const catalog = useQuery({
    enabled: open,
    queryKey: ['arc-subscription-editor', id],
    queryFn: () => getJson(path),
    retry: false,
  });
  const [gift, setGift] = useState(!subscription.id);
  const [tariff, setTariff] = useState('');
  const [deviceLimit, setDeviceLimit] = useState(String(devices));
  const [lteQuota, setLteQuota] = useState(String(quota));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [failed, setFailed] = useState(false);

  const [review, setReview] = useState(false);
  const [initial, setInitial] = useState({
    key_id: subscription.id,
    tariff_id: tariffId,
    device_limit: devices,
    lte_quota_gb: quota,
  });
  const tariffs = (catalog.data?.tariffs ?? []) as Array<{
    id: number;
    name: string;
    duration_days: number;
    device_limit: number;
    lte_quota_gb: number;
  }>;

  async function save(payload: Record<string, unknown>) {
    setReview(false);
    setBusy(true);
    setMessage('');
    try {
      await getJson(path, { method: 'PATCH', body: JSON.stringify(payload) });
      const fresh = await onSaved();
      setFailed(!fresh);
      setMessage(
        fresh ? 'Изменение сохранено.' : 'Сохранено, но данные не обновились. Обновите карточку.',
      );
      if (payload.action === 'set_plan_limits') {
        setTariff('');
        setInitial({
          key_id: subscription.id,
          tariff_id: tariff ? Number(tariff) : tariffId,
          device_limit: Number(deviceLimit),
          lte_quota_gb: Number(lteQuota),
        });
      }
    } catch (error) {
      setFailed(true);
      const refreshed = await onSaved();
      const code = (error as { data?: { error?: string } })?.data?.error;
      setMessage(
        !refreshed
          ? 'Не удалось подтвердить результат. Обновите страницу для проверки.'
          : code === 'subscription_changed'
            ? 'Параметры подписки уже изменились. Закройте и снова откройте управление, чтобы сверить лимиты.'
            : code === 'lte_identity_not_found'
              ? 'У пользователя нет отдельного профиля LTE. Расход не сброшен.'
              : code === 'invalid_tariff'
                ? 'Тариф недоступен. Выберите другой тариф.'
                : 'Операция не подтверждена. Проверьте обновлённые данные.',
      );
    } finally {
      setBusy(false);
    }
  }

  function saveLimits(event: FormEvent) {
    event.preventDefault();
    if (!review) {
      setReview(true);
      return;
    }
    void save({
      action: 'set_plan_limits',
      expected_limits: initial,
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
            setReview(false);
            setGift(!subscription.id);
            setInitial({
              key_id: subscription.id,
              tariff_id: tariffId,
              device_limit: devices,
              lte_quota_gb: quota,
            });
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
        {open && catalog.isLoading && (
          <p role="status" className="text-sm text-dark-400">
            Загружаем настройки…
          </p>
        )}
        {open && catalog.isError && (
          <p role="alert">
            Настройки недоступны.{' '}
            <button className={button} onClick={() => catalog.refetch()}>
              Повторить
            </button>
          </p>
        )}
        {catalog.data && !catalog.isError && (
          <>
            {subscription.id > 0 && !subscription.disabled && (
              <div className="ops-segment" role="group" aria-label="Управление доступом">
                <button
                  type="button"
                  disabled={busy}
                  aria-pressed={!gift}
                  onClick={() => setGift(false)}
                >
                  Срок и лимиты
                </button>
                <button
                  type="button"
                  disabled={busy}
                  aria-pressed={gift}
                  onClick={() => setGift(true)}
                >
                  Друг
                </button>
              </div>
            )}
            {!subscription.disabled && (
              <div hidden={!gift}>
                <FriendGrant
                  path={path}
                  subscription={subscription}
                  busy={busy}
                  setBusy={setBusy}
                  quota={quota}
                  visible={open && gift}
                  blocked={catalog.data.gift_blocked}
                  onSaved={onSaved}
                />
              </div>
            )}
            {subscription.id > 0 && (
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
                  <summary className="cursor-pointer py-2 text-sm font-semibold">
                    Тариф и лимиты
                  </summary>
                  <form
                    className="grid items-end gap-3 pt-2 sm:grid-cols-3"
                    onChange={() => setReview(false)}
                    onSubmit={saveLimits}
                  >
                    <label className="text-sm">
                      Тариф
                      <select
                        className={field}
                        value={tariff}
                        disabled={busy}
                        onChange={(event) => {
                          setTariff(event.target.value);
                          const selected = tariffs.find(
                            (item) => String(item.id) === event.target.value,
                          );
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
                    <div className="flex flex-wrap items-center gap-2 sm:col-span-3">
                      {review && (
                        <div
                          className="w-full rounded-xl bg-dark-800 p-4 text-sm text-dark-300"
                          role="status"
                        >
                          {tariff && (
                            <div className="flex flex-wrap justify-between gap-2">
                              <span>Тариф</span>
                              <strong>
                                {tariffs.find((item) => String(item.id) === tariff)?.name}
                              </strong>
                            </div>
                          )}
                          {initial.device_limit !== Number(deviceLimit) && (
                            <div className="flex justify-between gap-2">
                              <span>Устройства</span>
                              <strong>
                                {initial.device_limit} → {deviceLimit}
                              </strong>
                            </div>
                          )}
                          {initial.lte_quota_gb !== Number(lteQuota) && (
                            <div className="flex justify-between gap-2">
                              <span>Лимит LTE</span>
                              <strong>
                                {initial.lte_quota_gb} → {lteQuota} ГБ
                              </strong>
                            </div>
                          )}
                          <p className="mt-2 text-xs text-dark-400">Дата окончания сохранится.</p>
                        </div>
                      )}
                      <button
                        type="submit"
                        className={
                          review
                            ? 'rounded-xl bg-accent-500 px-4 py-2 text-sm disabled:opacity-50'
                            : button
                        }
                        disabled={
                          busy ||
                          (!tariff && devices === Number(deviceLimit) && quota === Number(lteQuota))
                        }
                      >
                        {review ? 'Подтвердить изменения' : 'Проверить изменения'}
                      </button>
                      {review && (
                        <button
                          type="button"
                          className={button}
                          disabled={busy}
                          onClick={() => setReview(false)}
                        >
                          Отмена
                        </button>
                      )}
                    </div>
                  </form>
                </details>
                <button
                  type="button"
                  className="mt-3 rounded-xl bg-error-500/10 px-4 py-2 text-sm text-error-400 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    if (
                      window.confirm('Обнулить использованный трафик обхода этого пользователя?')
                    ) {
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
            )}
          </>
        )}
      </div>
    </div>
  );
}
