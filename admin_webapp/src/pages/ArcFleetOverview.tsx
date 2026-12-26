import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { getJson, getOverview } from '@/arcvpn/api';
import { adminUtcDate } from '@/arcvpn/profileFormat';
import { nodeInventoryHost } from '@/lib/nodeAddress';

type Node = {
  address: string;
  name: string;
  connected: boolean;
  disabled: boolean;
  users_online: number;
  memory_used_pct?: number;
};
type Probe = { operator: string; target_path: string; outcome: string; checked_at: string };
const gb = (n?: number) =>
  n == null ? '—' : (n / 1024 ** 3).toLocaleString('ru-RU', { maximumFractionDigits: 2 }) + ' ГБ';

function probeSummary(rows: Probe[]) {
  const latest = new Map<string, Probe>();
  for (const row of rows) {
    const key = row.operator + ':' + row.target_path;
    const at = adminUtcDate(row.checked_at)?.getTime();
    if (!at || at < Date.now() - 86400000 || at > Date.now()) continue;
    if (at > (adminUtcDate(latest.get(key)?.checked_at)?.getTime() ?? 0)) latest.set(key, row);
  }
  const confirmed = [...latest.values()].filter((p) => ['ok', 'failed'].includes(p.outcome));
  if (!confirmed.length) return 'Нет подтверждённых проверок за сутки';
  const passed = confirmed.filter((p) => p.outcome === 'ok').length;
  return (
    'Успешные проверки за сутки · ' +
    passed +
    ' из ' +
    confirmed.length +
    ' · сетей ' +
    new Set(confirmed.map((p) => p.operator)).size
  );
}

export default function ArcFleetOverview() {
  const overview = useQuery({
    queryKey: ['fleet-overview'],
    queryFn: getOverview,
    refetchInterval: 60000,
  });
  const probes = useQuery({
    queryKey: ['fleet-probes'],
    queryFn: () => getJson('/api/admin/nodes/operator-probes'),
    refetchInterval: 60000,
  });
  const traffic = useQuery({
    queryKey: ['fleet-usage'],
    queryFn: () =>
      Promise.allSettled(
        [7, 30, 0].map((days) =>
          getJson(
            days
              ? '/api/admin/traffic/period?period=' + days + '&limit=10'
              : '/api/admin/traffic/retained-total',
          ),
        ),
      ),
    staleTime: 120000,
    refetchInterval: 300000,
  });
  const healthy = overview.data?.remnawave?.healthy === true && !overview.isError;
  const nodes: Node[] = healthy ? overview.data?.remnawave.nodes || [] : [];
  const active = nodes.filter((n) => !n.disabled);
  const attention = active.filter((n) => !n.connected || (n.memory_used_pct ?? 0) > 85);
  const capacity = useQuery({
    queryKey: ['fleet-capacity', active.map((n) => n.address)],
    queryFn: () =>
      Promise.allSettled(
        active.map((n) =>
          getJson(
            '/api/admin/nodes/capacity?host=' +
              encodeURIComponent(nodeInventoryHost(n.address)) +
              '&range=7d',
          ),
        ),
      ),
    enabled: !!active.length,
    staleTime: 120000,
    refetchInterval: 300000,
  });
  const estimates =
    capacity.data?.flatMap((res, i) => {
      const spare =
        res.status === 'fulfilled' ? res.value.network_user_estimate?.additional_users : null;
      return active[i].connected && Number.isFinite(spare) ? [spare as number] : [];
    }) || [];
  const warning = (node: Node) =>
    node.disabled
      ? 'Отключена'
      : !node.connected
        ? 'Нет связи'
        : (node.memory_used_pct ?? 0) > 85
          ? 'Память ' + node.memory_used_pct + '%'
          : 'В сети';
  return (
    <div className="space-y-4">
      <div className="control-plans">
        <section className="control-card">
          <p>Подключения к нодам</p>
          <strong className="text-3xl">
            {active.length ? active.reduce((a, n) => a + n.users_online, 0) : '—'}
          </strong>
          <p>Один человек может быть подключён к нескольким нодам.</p>
        </section>
        <section className="control-card">
          <p>Требуют проверки</p>
          <strong className={'text-3xl ' + (attention.length ? 'text-warning-300' : '')}>
            {active.length ? attention.length : '—'}
          </strong>
          <p>Нет связи или занято более 85% памяти. Отключённые ноды исключены.</p>
        </section>
        <section className="control-card">
          <p>Запас мест по оценке за 7 дней</p>
          <strong className="text-3xl">
            {estimates.length ? estimates.reduce((sum, n) => sum + n, 0) : '—'}
          </strong>
          <p>
            {estimates.length
              ? 'Нод с оценкой · ' + estimates.length + ' из ' + active.length
              : 'Недостаточно замеров для оценки'}
          </p>
        </section>
      </div>
      <section className="control-card">
        <div className="control-row">
          <h2>Состояние нод</h2>
          <Link className="ops-refresh" to="/admin/remnawave?tab=nodes">
            Все ноды
          </Link>
        </div>
        {!nodes.length && (
          <p>
            {overview.isLoading
              ? 'Проверяем…'
              : healthy
                ? 'Список нод пуст'
                : 'Нет свежих данных панели'}
          </p>
        )}
        {[...attention, ...nodes.filter((n) => !attention.includes(n))].map((n) => (
          <Link
            key={n.address}
            className="control-row"
            to={'/admin/remnawave/nodes/' + encodeURIComponent(n.address)}
          >
            <span className="text-accent-300">{n.name}</span>
            <span
              className={
                n.disabled
                  ? 'text-dark-400'
                  : attention.includes(n)
                    ? 'text-warning-300'
                    : 'text-success-400'
              }
            >
              {warning(n)}
            </span>
          </Link>
        ))}
        <div className="control-row">
          <strong>LTE / CDN</strong>
          <p>
            {probes.isError
              ? 'Источник проверок недоступен'
              : probeSummary(probes.data?.results || [])}
          </p>
        </div>
      </section>
      <section className="control-card">
        <div className="control-row">
          <h2>Трафик</h2>
          <Link className="ops-refresh" to="/admin/traffic-usage">
            По пользователям
          </Link>
        </div>
        <div className="grid grid-cols-3 gap-3 text-sm text-dark-400">
          <span>Период</span>
          <span>Основной</span>
          <span>LTE / CDN</span>
        </div>
        {['7 дней', '30 дней', 'Вся история'].map((label, i) => {
          const res = traffic.data?.[i];
          const item = res?.status === 'fulfilled' ? res.value : undefined;
          return (
            <div key={label} className="grid grid-cols-3 gap-3 text-sm">
              <span>{label}</span>
              {['main', 'lte'].map((group) => (
                <span key={group}>
                  {gb(i === 2 ? item?.[group] : item?.groups?.[group]?.bytes)}
                </span>
              ))}
            </div>
          );
        })}
        <p>Периоды в UTC. История доступна с начала учёта ArcVPN.</p>
        {traffic.data?.some((r) => r.status === 'rejected') && (
          <button className="ops-refresh" onClick={() => traffic.refetch()}>
            Повторить загрузку трафика
          </button>
        )}
      </section>
    </div>
  );
}
