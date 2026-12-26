import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router';
import { resolveAdminBackTarget } from '@/components/admin/AdminBackButton';
import { usePermissionStore } from '@/store/permissions';
import { adminDate, adminUtcDate } from '@/arcvpn/profileFormat';
import { QRCodeSVG } from 'qrcode.react';
import { getJson } from '@/arcvpn/api';
import { BackIcon, UserPlusIcon } from '@/components/icons';

type Guest = {
  id: number;
  label: string;
  expires_at: string;
  device_limit: number;
  devices_used: number;
  lte_quota_gb: number;
  state: string;
  online: boolean | null;
  last_activity: string | null;
  sub_url: string | null;
};
const field = 'w-full rounded-xl border border-dark-700 bg-dark-800 p-3 text-dark-100';

export default function AdminFriendSubscriptions() {
  const manage = usePermissionStore((state) => state.hasPermission('subscriptions:manage'));
  if (!manage) return <p role="alert">Нет прав на управление гостевыми ссылками.</p>;
  return <GuestAccess />;
}

function GuestAccess() {
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const selected = Number(params.get('guest'));
  const loadSequence = useRef(0);
  const [items, setItems] = useState<Guest[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [label, setLabel] = useState('');
  const [days, setDays] = useState('3');
  const [devices, setDevices] = useState('3');
  const [quota, setQuota] = useState(15);
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const [qrId, setQrId] = useState<number | null>(null);
  const qrPanel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (qrId === null) return;
    qrPanel.current?.focus({ preventScroll: true });
    qrPanel.current?.scrollIntoView?.({ block: 'center' });
  }, [qrId]);
  const qr = items.find((item) => item.id === qrId && item.state === 'active' && item.sub_url);
  const [loadError, setLoadError] = useState(false);
  async function load() {
    const sequence = ++loadSequence.current;
    try {
      const result = await getJson('/api/admin/friend-subscriptions');
      if (sequence !== loadSequence.current) return;
      setItems(result.subscriptions);
      setLoadError(false);
    } catch {
      if (sequence !== loadSequence.current) return;
      setQrId(null);
      setLoadError(true);
    } finally {
      if (sequence === loadSequence.current) setLoading(false);
    }
  }
  useEffect(() => {
    if (busy) {
      loadSequence.current++;
      return;
    }
    void load();
    const timer = setInterval(load, 30000);
    return () => {
      loadSequence.current++;
      clearInterval(timer);
    };
  }, [busy]);
  useEffect(() => {
    if (!qr) return;
    const time = (adminUtcDate(qr.expires_at)?.getTime() ?? 0) - Date.now();
    if (time > 2_147_483_647) return;
    const timer = window.setTimeout(
      () => {
        setQrId(null);
        void load();
      },
      Math.max(time, 0),
    );
    return () => window.clearTimeout(timer);
  }, [qr]);
  const visible = selected ? items.filter((item) => item.id === selected) : items;
  function showAll() {
    setQrId(null);
    setParams({}, { replace: true, state: location.state });
  }
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await getJson('/api/admin/friend-subscriptions', {
        method: 'POST',
        body: JSON.stringify({
          label,
          days: Number(days),
          device_limit: Number(devices),
          lte_quota_gb: quota,
          request_id: requestId,
        }),
      });
      setItems(result.subscriptions);
      const created = result.subscriptions.find((item: Guest) => item.id === result.created_id);
      if (created?.sub_url) {
        showAll();
        setQrId(created.id);
        setLabel('');
        setRequestId(crypto.randomUUID());
      } else if (created?.state === 'failed' || created?.state === 'deleting') {
        setError(
          'Создание не завершилось. Неиспользуемый доступ удаляется; можно попробовать снова.',
        );
        setRequestId(crypto.randomUUID());
      } else setNotice('Создание ещё выполняется. Подписка появится в списке.');
    } catch (err) {
      setError(
        err instanceof Error && err.message.includes('403')
          ? 'Запрос отклонён. Перезагрузите страницу и войдите в админку заново, если потребуется.'
          : 'Не удалось создать доступ. Обновите список перед повторной попыткой: создание могло завершиться на сервере.',
      );
    } finally {
      setBusy(false);
    }
  };
  const remove = async (item: Guest) => {
    if (!window.confirm(`Отключить и удалить доступ «${item.label}»?`)) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await getJson(`/api/admin/friend-subscriptions/${item.id}`, { method: 'DELETE' });
      setItems((prev) => prev.filter((row) => row.id !== item.id));
      setQrId(null);
      if (selected) showAll();
      setNotice('Доступ отключён.');
    } catch {
      setError('Не удалось отключить доступ. Повторите попытку.');
    } finally {
      setBusy(false);
    }
  };
  const copy = async (url: string) => {
    setError('');
    setNotice('');
    try {
      await navigator.clipboard.writeText(url);
      setNotice('Ссылка скопирована.');
    } catch {
      setError('Не удалось скопировать. Выделите ссылку под QR-кодом.');
    }
  };
  return (
    <div className="mx-auto max-w-4xl space-y-6 pb-12">
      <header className="flex items-center gap-3">
        <button
          aria-label="Назад к пользователям"
          className={field + ' !w-auto'}
          onClick={() => navigate(resolveAdminBackTarget(location.state, '/admin/users'))}
        >
          <BackIcon />
        </button>
        <div>
          <h1 className="text-xl font-bold">Гостевые ссылки</h1>
          <p className="text-sm text-dark-400">
            Отдельная ссылка без аккаунта. Для зарегистрированного пользователя откройте «Друг» в
            его карточке.
          </p>
        </div>
      </header>
      {!selected && (
        <form onSubmit={create} className="space-y-4 rounded-2xl border border-dark-700 p-5">
          <h2 className="font-semibold">Создать подписку</h2>
          <label className="block text-sm">
            Название
            <input
              className={field + ' mt-2'}
              value={label}
              maxLength={80}
              required
              placeholder="Например, выходные"
              onChange={(e) => {
                setLabel(e.target.value);
                setRequestId(crypto.randomUUID());
              }}
              disabled={busy}
            />
          </label>
          <div className="grid gap-4 sm:grid-cols-3">
            <label className="text-sm">
              Срок, дней
              <input
                className={field + ' mt-2'}
                type="number"
                min={0.5}
                step={0.5}
                max={90}
                value={days}
                onChange={(e) => {
                  setDays(e.target.value);
                  setRequestId(crypto.randomUUID());
                }}
                required
                disabled={busy}
              />
            </label>
            <label className="text-sm">
              Устройств
              <input
                className={field + ' mt-2'}
                type="number"
                min={1}
                max={15}
                value={devices}
                onChange={(e) => {
                  setDevices(e.target.value);
                  setRequestId(crypto.randomUUID());
                }}
                required
                disabled={busy}
              />
            </label>
            <label className="text-sm">
              Обход LTE/CDN, ГБ
              <select
                className={field + ' mt-2'}
                value={quota}
                onChange={(e) => {
                  setQuota(Number(e.target.value));
                  setRequestId(crypto.randomUUID());
                }}
                disabled={busy}
              >
                {[5, 10, ...Array.from({ length: 33 }, (_, i) => (i + 1) * 15)].map((v) => (
                  <option key={v} value={v}>
                    {v} ГБ
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="text-sm text-dark-400">
            0,5 дня — 12 часов. Срок начинается сразу. Одну ссылку можно раздать нескольким людям;
            лимиты устройств и обхода общие для всех.
          </p>
          <button
            disabled={busy || !label.trim()}
            className="flex items-center gap-2 rounded-xl bg-accent-500 px-5 py-3 font-semibold disabled:opacity-50"
          >
            <UserPlusIcon />
            {busy ? 'Выполняется…' : 'Создать доступ'}
          </button>
        </form>
      )}
      {selected > 0 && (
        <button className="rounded-xl bg-dark-800 px-4 py-2 text-sm" onClick={showAll}>
          Все гостевые ссылки
        </button>
      )}
      {loadError && (
        <p role="alert">
          Список недоступен.{' '}
          <button className="text-accent-400" onClick={load}>
            Повторить
          </button>
        </p>
      )}
      {error && (
        <p role="alert" className="text-error-400">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="text-dark-300">
          {notice}
        </p>
      )}
      {qr?.sub_url && (
        <section
          ref={qrPanel}
          tabIndex={-1}
          aria-label="QR-код гостевого доступа"
          className="space-y-4 rounded-2xl border border-dark-700 bg-dark-900 p-5"
        >
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-semibold">{qr.label}</h2>
            <button onClick={() => setQrId(null)} className="text-sm text-dark-400">
              Скрыть QR
            </button>
          </div>
          <div className="w-fit max-w-full rounded-xl bg-white p-4">
            <QRCodeSVG
              style={{ width: '100%', height: 'auto', maxWidth: 220 }}
              value={qr.sub_url}
              size={220}
              level="M"
            />
          </div>
          <p className="text-sm text-dark-400">
            Сканируйте в VPN-клиенте или скопируйте ссылку для импорта.
          </p>
          <code className="block break-all text-xs text-dark-300">{qr.sub_url}</code>
          <button className={field + ' !w-auto'} onClick={() => copy(qr.sub_url!)}>
            Скопировать ссылку
          </button>
        </section>
      )}
      <section className="space-y-3">
        <h2 className="font-semibold">Созданные подписки</h2>
        {loading ? (
          <p className="text-dark-400">Загрузка…</p>
        ) : loadError ? null : !visible.length ? (
          <p className="text-dark-400">
            {selected ? 'Ссылка больше недоступна.' : 'Пока нет временных подписок.'}
          </p>
        ) : (
          visible.map((item) => (
            <article key={item.id} className="rounded-xl border border-dark-700 p-4">
              <h3 className="break-words font-semibold">{item.label}</h3>
              <p
                title="Статус по соединениям за последние 3 минуты; фоновые проверки клиента тоже могут поддерживать онлайн."
                className={'mt-2 text-sm ' + (item.online ? 'text-success-400' : 'text-dark-400')}
              >
                {item.online === null
                  ? 'Нет данных о подключении'
                  : item.online
                    ? 'Онлайн'
                    : 'Не в сети'}
                {!item.online &&
                  item.last_activity &&
                  ` · Последнее подключение: ${adminDate(item.last_activity) + ' МСК'}`}
              </p>
              <p className="mt-2 text-sm text-dark-400">
                До {adminDate(item.expires_at) + ' МСК'} · устройств {item.devices_used}/
                {item.device_limit} · обход {item.lte_quota_gb} ГБ
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-4">
                {item.sub_url ? (
                  <>
                    <button
                      onClick={() => setQrId(item.id)}
                      className="rounded-xl bg-dark-800 px-4 py-2 text-accent-400"
                    >
                      QR-код
                    </button>
                    <button
                      onClick={() => copy(item.sub_url!)}
                      className="rounded-xl bg-dark-800 px-4 py-2 text-dark-300"
                    >
                      Копировать
                    </button>
                  </>
                ) : (
                  <span className="text-sm text-dark-400">
                    {item.state === 'deleting'
                      ? 'Удаляется'
                      : item.state === 'pending'
                        ? 'Создаётся'
                        : item.state === 'failed'
                          ? 'Ошибка создания, доступ удаляется'
                          : 'Срок истёк'}
                  </span>
                )}
                <button
                  disabled={busy}
                  onClick={() => remove(item)}
                  className="rounded-xl bg-error-500/10 px-4 py-2 text-sm text-error-400 disabled:opacity-50"
                >
                  Удалить
                </button>
              </div>
            </article>
          ))
        )}
      </section>
    </div>
  );
}
