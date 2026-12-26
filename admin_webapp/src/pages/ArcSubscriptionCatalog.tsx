import { adminFetch } from '@/arcvpn/adminFetch';
import { useEffect, useState } from 'react';
type Profile = {
  source_name: string;
  display_name: string;
  enabled: boolean;
  include_in_auto: boolean;
  protocol_label: string;
  sort_order: number;
};
export default function ArcSubscriptionCatalog() {
  const [revision, setRevision] = useState('');
  const [original, setOriginal] = useState<Profile[]>([]);
  const accept = (data: { profiles: Profile[]; revision: string }) => {
    if (
      !Array.isArray(data.profiles) ||
      !data.revision ||
      !data.profiles.every(
        (p) =>
          p &&
          typeof p.protocol_label === 'string' &&
          typeof p.source_name === 'string' &&
          typeof p.display_name === 'string',
      )
    )
      throw new Error();
    setRevision(data.revision);
    setOriginal(data.profiles);
    setProfiles(data.profiles);
  };
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(false);
  useEffect(() => {
    adminFetch('/api/admin/subscription-catalog', { credentials: 'include' })
      .then(async (r) => {
        if (!r.ok) throw new Error();
        accept(await r.json());
      })
      .catch(() => setMessage('Не удалось загрузить структуру подписки.'));
  }, []);
  const visible = profiles.filter(
    (p) =>
      !/(Германия|Канада|Франция|Албания)/.test(p.source_name) &&
      !p.protocol_label.includes('Hysteria') &&
      !/(Обход|LTE|Лучший|Ютуб)/.test(p.source_name),
  );
  const update = (source: string, patch: Partial<Profile>) => {
    setProfiles(profiles.map((p) => (p.source_name === source ? { ...p, ...patch } : p)));
    setPreview(false);
  };
  const move = (source: string, direction: number) => {
    const visibleIndex = visible.findIndex((p) => p.source_name === source);
    const neighbor = visible[visibleIndex + direction];
    if (!neighbor) return;
    const index = profiles.findIndex((p) => p.source_name === source);
    const target = profiles.findIndex((p) => p.source_name === neighbor.source_name);
    const next = [...profiles];
    [next[index], next[target]] = [next[target], next[index]];
    setProfiles(next);
    setPreview(false);
  };
  const save = async () => {
    setBusy(true);
    try {
      const r = await adminFetch('/api/admin/subscription-catalog', {
        method: 'PATCH',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profiles: visible, partial: true, revision }),
      });
      if (r.status === 409) {
        setPreview(false);
        setMessage('Каталог уже изменился. Обновите страницу и сравните данные.');
        return;
      }
      if (!r.ok) throw new Error();
      accept(await r.json());
      setMessage('Структура опубликована. Клиентам нужно обновить подписку.');
      setPreview(false);
    } catch {
      setMessage('Не удалось сохранить структуру.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="mt-8 space-y-3">
      <h2 className="text-xl font-semibold">Локации в подписке</h2>
      <p className="text-sm text-dark-400">
        Названия, порядок и выдача существующих профилей. Новые серверы здесь не создаются.
        Балансировщики редактируются выше.
      </p>
      {visible.map((p, index) => (
        <article key={p.source_name} className="rounded-xl border border-dark-700 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex-1 text-xs text-dark-400">
              {p.source_name}
              <input
                disabled={busy}
                value={p.display_name}
                maxLength={120}
                onChange={(e) => update(p.source_name, { display_name: e.target.value })}
                className="mt-1 w-full rounded-lg bg-dark-900 p-2 text-sm text-dark-100"
              />
            </label>
            <button
              className="ops-refresh"
              disabled={index === 0 || busy}
              aria-label={`Поднять ${p.display_name}`}
              onClick={() => move(p.source_name, -1)}
            >
              ↑
            </button>
            <button
              className="ops-refresh"
              disabled={index === visible.length - 1 || busy}
              aria-label={`Опустить ${p.display_name}`}
              onClick={() => move(p.source_name, 1)}
            >
              ↓
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-4 text-sm">
            <label>
              <input
                disabled={busy}
                type="checkbox"
                checked={p.enabled}
                onChange={(e) => update(p.source_name, { enabled: e.target.checked })}
              />{' '}
              Выдавать в подписке
            </label>
            {['Польша', 'Нидерланды', 'Швеция'].includes(p.source_name) ? (
              <span className="text-dark-400">Алиас: не добавляет вес в автовыборе</span>
            ) : (
              <label>
                <input
                  disabled={busy}
                  type="checkbox"
                  checked={p.include_in_auto}
                  onChange={(e) => update(p.source_name, { include_in_auto: e.target.checked })}
                />{' '}
                Участвует в автовыборе
              </label>
            )}
            <span className="text-dark-400">{p.protocol_label}</span>
          </div>
        </article>
      ))}
      {visible.length > 0 && (
        <div className="flex flex-wrap gap-3">
          <button
            disabled={
              busy ||
              !revision ||
              profiles === original ||
              visible.some((p) => !p.display_name.trim())
            }
            onClick={() => setPreview(true)}
            className="ops-primary"
          >
            Предпросмотр структуры
          </button>
          <button
            disabled={busy || profiles === original}
            className="ops-refresh"
            onClick={() => {
              setProfiles(original);
              setPreview(false);
              setMessage('');
            }}
          >
            Отменить изменения
          </button>
        </div>
      )}
      {preview && (
        <div className="rounded-xl border border-dark-700 p-4">
          <ol className="space-y-1">
            {visible.map((p, i) => (
              <li key={p.source_name}>
                {i + 1}. {p.display_name}
                {!p.enabled ? ' · отключена' : p.include_in_auto ? ' · автовыбор' : ''}
              </li>
            ))}
          </ol>
          <button disabled={busy} onClick={save} className="ops-primary mt-4">
            Опубликовать структуру
          </button>
        </div>
      )}
      {message && (
        <p role="status" className="text-sm text-primary-300">
          {message}
        </p>
      )}
    </section>
  );
}
