import ArcFleetOverview from './ArcFleetOverview';
import { nodeInventoryHost } from '../lib/nodeAddress';
import { useState, useMemo } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import ArcBalancers from './ArcBalancers';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { adminRemnawaveApi, type NodeInfo, type NodeRealtimeStats } from '../api/adminRemnawave';
import { usePlatform } from '../platform/hooks/usePlatform';
import { formatUptime } from '../utils/format';
import { getFlagEmoji } from '../utils/subscriptionHelpers';
import { StatCard } from '../components/stats';
import {
  ServerIcon,
  ChartIcon,
  GlobeIcon,
  HeartbeatIcon,
  PowerIcon,
  WarningCircleIcon,
  CpuIcon,
  MemoryIcon,
  StatUptimeIcon,
  UsersIcon,
  RemnawaveIcon,
  XrayIcon,
  DownloadIcon,
  UploadIcon,
  BackIcon,
  ChevronRightIcon,
} from '../components/icons';
import { usePermissionStore } from '../store/permissions';
import { Skeleton, SkeletonGroup } from '../components/ui/skeleton';
import { getJson } from '@/arcvpn/api';

const formatBytes = (bytes: number): string => {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB', 'PB', 'EB'];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(k)), sizes.length - 1);
  return parseFloat((bytes / k ** i).toFixed(2)) + ' ' + sizes[i];
};

// Алгоритмический ISO 3166-1 alpha-2 → regional indicator. Глобус-fallback
// сохранён для случая пустого кода (важно для UI-плейсхолдеров).
const getCountryFlag = (code: string | null | undefined): string => getFlagEmoji(code) || '🌍';

// The panel's provider.faviconLink is the provider's site URL (e.g.
// "https://waicore.com/"), not an image. Resolve it to an actual favicon
// image via Google's favicon service, the same way the panel renders it.
const providerFaviconUrl = (link: string | null | undefined): string | null => {
  if (!link) return null;
  try {
    const host = new URL(link).hostname;
    return host ? `https://www.google.com/s2/favicons?domain=${host}&sz=64` : null;
  } catch {
    return null;
  }
};

// Realtime interface throughput (bytes/s) → network-style speed, matching the
// panel exactly: the unit step is by 1024 bytes, but the value is shown in bits
// (×8 / 1000), e.g. 341 KB/s → "2728 Kb/s", 1.34 MB/s → "10.72 Mb/s".
const formatSpeed = (bytesPerSec: number): string => {
  const bps = bytesPerSec || 0;
  const bits = bps * 8;
  if (bps < 1024) return `${bits.toFixed(0)} b/s`;
  if (bps < 1024 ** 2) return `${(bits / 1000).toFixed(2)} Kb/s`;
  if (bps < 1024 ** 3) return `${(bits / 1e6).toFixed(2)} Mb/s`;
  return `${(bits / 1e9).toFixed(2)} Gb/s`;
};

function NodeTrafficBreakdown({
  title,
  items,
}: {
  title: string;
  items: { tag: string; downloadBytes: number; uploadBytes: number; totalBytes: number }[];
}) {
  return (
    <div className="space-y-1">
      <p className="text-[10px] font-medium uppercase tracking-wide text-dark-500">{title}</p>
      {[...items]
        .sort((a, b) => b.totalBytes - a.totalBytes)
        .map((it) => (
          <div
            key={it.tag}
            className="flex items-center justify-between gap-3 rounded-lg bg-dark-900/50 px-2.5 py-1.5"
          >
            <span className="min-w-0 flex-1 truncate text-xs text-dark-200">{it.tag}</span>
            <div className="flex shrink-0 gap-2.5 font-mono text-[11px] text-dark-400">
              <span>↓ {formatBytes(it.downloadBytes)}</span>
              <span>↑ {formatBytes(it.uploadBytes)}</span>
              <span className="font-medium text-dark-300">{formatBytes(it.totalBytes)}</span>
            </div>
          </div>
        ))}
    </div>
  );
}

interface NodeCardProps {
  node: NodeInfo;
  registryState?: string;
  providerName?: string;
  isCdnOrigin?: boolean;
  realtime?: NodeRealtimeStats;
}

function NodeCard({ node, registryState, providerName, isCdnOrigin, realtime }: NodeCardProps) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const isUp = node.is_connected && node.is_node_online && !node.is_disabled;
  const dotColor = node.is_disabled ? 'bg-dark-500' : isUp ? 'bg-success-400' : 'bg-error-400';
  const statusText = node.is_disabled
    ? t('admin.remnawave.nodes.disabled', 'Disabled')
    : isUp
      ? t('admin.remnawave.nodes.online', 'Online')
      : t('admin.remnawave.nodes.offline', 'Offline');

  const s = node.system?.stats;
  const memTotal = s ? s.memoryUsed + s.memoryFree : 0;
  const ramPct = memTotal > 0 && s ? Math.round((s.memoryUsed / memTotal) * 100) : null;
  const loadAvg = s?.loadAvg?.length
    ? s.loadAvg
        .slice(0, 3)
        .map((n) => n.toFixed(2))
        .join('  ')
    : null;
  const rx = s?.interface?.rxBytesPerSec ?? 0;
  const tx = s?.interface?.txBytesPerSec ?? 0;

  const used = node.traffic_used_bytes ?? 0;
  const limit = node.traffic_limit_bytes ?? 0;
  const trafficPct = limit > 0 ? Math.min(100, (used / limit) * 100) : null;

  // Provider name: realtime metrics first, fall back to the node's own provider.
  const providerLabel = providerName || node.provider_name;
  const providerFavicon = providerFaviconUrl(node.provider_favicon);
  const stateTag =
    registryState && /^(retired|returned|pending|provisioning)/i.test(registryState)
      ? registryState
      : null;

  // Per-node traffic breakdown (merged from the former Traffic tab) — shown in
  // an accordion that toggles when the card is clicked.
  const inbounds = realtime?.inbounds ?? [];
  const outbounds = realtime?.outbounds ?? [];
  const hasBreakdown = inbounds.length + outbounds.length > 0;

  const ramColorClass =
    ramPct === null
      ? ''
      : ramPct > 85
        ? 'text-error-400'
        : ramPct > 65
          ? 'text-warning-400'
          : 'text-dark-400';

  // Модалка — сосед кликабельного блока, а не его потомок: портал уносит её
  // в document.body только по DOM, а события React прогоняет по дереву
  // компонентов, и клики внутри неё всплывали бы в onClick карточки.
  return (
    <>
      <div
        className={`rounded-xl border border-dark-700 bg-dark-800/50 p-3.5 transition-colors hover:border-dark-600 ${
          hasBreakdown ? 'cursor-pointer' : ''
        }`}
        onClick={hasBreakdown ? () => setExpanded((v) => !v) : undefined}
      >
        {/* Identity + actions */}
        <div className="ops-node-heading">
          <div className="ops-node-identity">
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${dotColor} ${isUp ? 'animate-pulse' : ''}`}
              title={statusText}
            />
            <span className="ops-node-count" title="Пользователи онлайн">
              <UsersIcon className="h-4 w-4" />
              <span className="sr-only">Пользователи онлайн</span>
              <span>{node.users_online ?? 0}</span>
            </span>
            <span className="shrink-0 text-base leading-none">
              {getCountryFlag(node.country_code)}
            </span>
            <h3 className="min-w-0 font-semibold text-dark-100">{node.name}</h3>
            {(!isUp || stateTag || providerLabel || providerFavicon) && (
              <div className="ops-node-tags">
                {!isUp && <span className="text-xs text-warning-300">{statusText}</span>}
                {stateTag && (
                  <span
                    className="max-w-24 truncate rounded bg-warning-500/15 px-1.5 py-0.5 text-[10px] text-warning-400"
                    title={`Реестр ArcVPN: ${registryState}`}
                  >
                    {/^(retired|returned)/i.test(stateTag) ? 'Выведена' : 'Подготовка'}
                  </span>
                )}
                {(providerLabel || providerFavicon) && (
                  <span className="flex min-w-0 max-w-[7rem] shrink items-center gap-1 rounded-md bg-accent-500/15 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-accent-300">
                    {providerFavicon && (
                      <img
                        src={providerFavicon}
                        alt=""
                        className="h-3 w-3 shrink-0 rounded-[2px]"
                        onError={(e) => {
                          e.currentTarget.style.display = 'none';
                        }}
                      />
                    )}
                    {providerLabel && <span className="truncate">{providerLabel}</span>}
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="ops-node-actions">
            {isCdnOrigin && (
              <Link
                to={`/admin/remnawave/nodes/${encodeURIComponent(node.address)}?tab=availability`}
                onClick={(event) => event.stopPropagation()}
                className="ops-node-link"
              >
                Проверки CDN
              </Link>
            )}
            <Link
              to={`/admin/remnawave/nodes/${encodeURIComponent(node.address)}`}
              onClick={(event) => event.stopPropagation()}
              className="ops-node-link ops-node-stats"
              aria-label={`Открыть статистику ${node.name}`}
            >
              Статистика <ChevronRightIcon className="h-4 w-4" />
            </Link>
            {hasBreakdown && (
              <ChevronRightIcon
                className={`h-4 w-4 text-dark-500 transition-transform ${
                  expanded ? 'rotate-90' : ''
                }`}
              />
            )}
          </div>
        </div>

        {/* Address + traffic + uptime */}
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-dark-400">
          <span className="flex min-w-0 max-w-full items-center gap-1 font-mono text-dark-500">
            <GlobeIcon className="h-3 w-3 shrink-0" />
            <span className="truncate">{node.address}</span>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="text-dark-300">{formatBytes(used)}</span>
            {trafficPct !== null && (
              <span className="h-1 w-16 overflow-hidden rounded-full bg-dark-700">
                <span
                  className="block h-full rounded-full bg-accent-500"
                  style={{ width: `${trafficPct}%` }}
                />
              </span>
            )}
            <span className="text-dark-500">/ {limit > 0 ? formatBytes(limit) : '∞'}</span>
          </span>
          {node.xray_uptime > 0 && (
            <span className="flex items-center gap-1 text-dark-500">
              <StatUptimeIcon className="h-3 w-3" />
              {formatUptime(node.xray_uptime)}
            </span>
          )}
        </div>

        {/* Live metrics — mobile: 3 fixed rows so wrapping speeds don't reflow;
          desktop (sm+): the original single wrap row, wide enough not to jump. */}
        {(ramPct !== null || loadAvg || rx > 0 || tx > 0 || node.versions) && (
          <>
            {/* Mobile: processor · traffic · versions */}
            <div className="mt-2 space-y-1 border-t border-dark-700/60 pt-2 font-mono text-[10.5px] tabular-nums text-dark-500 sm:hidden">
              {(loadAvg || ramPct !== null) && (
                <div className="flex items-center gap-3">
                  {loadAvg && (
                    <span className="flex items-center gap-1" title="load average 1 / 5 / 15 min">
                      <CpuIcon className="h-3 w-3 shrink-0 text-dark-500" />
                      {loadAvg}
                    </span>
                  )}
                  {ramPct !== null && (
                    <span className="flex items-center gap-1.5" title="RAM">
                      <MemoryIcon className="h-3 w-3 shrink-0 text-dark-500" />
                      <span className={ramColorClass}>{ramPct}%</span>
                      <span className="h-1 w-10 overflow-hidden rounded-full bg-dark-700">
                        <span
                          className="block h-full rounded-full bg-dark-400"
                          style={{ width: `${ramPct}%` }}
                        />
                      </span>
                    </span>
                  )}
                </div>
              )}
              {(rx > 0 || tx > 0) && (
                <div className="flex items-center gap-4">
                  <span className="flex items-center gap-1">
                    <DownloadIcon className="h-3 w-3 shrink-0 text-success-400" />
                    {formatSpeed(rx)}
                  </span>
                  <span className="flex items-center gap-1">
                    <UploadIcon className="h-3 w-3 shrink-0 text-accent-400" />
                    {formatSpeed(tx)}
                  </span>
                </div>
              )}
              {(node.versions?.node || node.versions?.xray) && (
                <div className="flex items-center gap-3 text-dark-600">
                  {node.versions?.node && (
                    <span className="flex items-center gap-1" title="remnanode">
                      <RemnawaveIcon className="h-3 w-3 shrink-0" />
                      {node.versions.node}
                    </span>
                  )}
                  {node.versions?.xray && (
                    <span className="flex items-center gap-1" title="xray core">
                      <XrayIcon className="h-3 w-3 shrink-0" />
                      {node.versions.xray}
                    </span>
                  )}
                </div>
              )}
            </div>

            {/* Desktop: single wrap row (original) */}
            <div className="mt-2 hidden flex-wrap items-center gap-x-3 gap-y-1 border-t border-dark-700/60 pt-2 font-mono text-[10.5px] tabular-nums text-dark-500 sm:flex">
              {ramPct !== null && (
                <span className="flex items-center gap-1.5" title="RAM">
                  <MemoryIcon className="h-3 w-3 text-dark-500" />
                  <span className={ramColorClass}>{ramPct}%</span>
                  <span className="h-1 w-10 overflow-hidden rounded-full bg-dark-700">
                    <span
                      className="block h-full rounded-full bg-dark-400"
                      style={{ width: `${ramPct}%` }}
                    />
                  </span>
                </span>
              )}
              {loadAvg && (
                <span className="flex items-center gap-1" title="load average 1 / 5 / 15 min">
                  <CpuIcon className="h-3 w-3 text-dark-500" />
                  {loadAvg}
                </span>
              )}
              <span className="flex items-center gap-2">
                <span className="flex items-center gap-0.5">
                  <DownloadIcon className="h-3 w-3 text-success-400" />
                  {formatSpeed(rx)}
                </span>
                <span className="flex items-center gap-0.5">
                  <UploadIcon className="h-3 w-3 text-accent-400" />
                  {formatSpeed(tx)}
                </span>
              </span>
              {(node.versions?.node || node.versions?.xray) && (
                <span className="ml-auto flex items-center gap-2.5 text-dark-600">
                  {node.versions?.node && (
                    <span className="flex items-center gap-1" title="remnanode">
                      <RemnawaveIcon className="h-3 w-3" />
                      {node.versions.node}
                    </span>
                  )}
                  {node.versions?.xray && (
                    <span className="flex items-center gap-1" title="xray core">
                      <XrayIcon className="h-3 w-3" />
                      {node.versions.xray}
                    </span>
                  )}
                </span>
              )}
            </div>
          </>
        )}

        {/* Per-node traffic accordion (merged from the former Traffic tab) */}
        {expanded && hasBreakdown && (
          <div
            className="mt-3 space-y-3 border-t border-dark-700/60 pt-3"
            onClick={(e) => e.stopPropagation()}
          >
            {inbounds.length > 0 && (
              <NodeTrafficBreakdown
                title={t('admin.remnawave.traffic.inbounds', 'Inbounds')}
                items={inbounds}
              />
            )}
            {outbounds.length > 0 && (
              <NodeTrafficBreakdown
                title={t('admin.remnawave.traffic.outbounds', 'Outbounds')}
                items={outbounds}
              />
            )}
          </div>
        )}
      </div>
    </>
  );
}

interface NodesTabProps {
  nodes: NodeInfo[];
  providerByUuid: Record<string, string>;
  realtimeByUuid: Record<string, NodeRealtimeStats>;
  isLoading: boolean;
}

function NodesTab({ nodes, providerByUuid, realtimeByUuid, isLoading }: NodesTabProps) {
  const { t } = useTranslation();
  const canManage = usePermissionStore((s) => s.hasPermission('nodes:preflight'));
  const currentHosts = new Set([
    '87.251.19.197',
    '88.216.62.135',
    '136.148.220.228',
    '45.141.202.248',
  ]);
  const visibleNodes = nodes;
  const { data: registry } = useQuery({
    queryKey: ['arcvpn-node-registry'],
    queryFn: () =>
      import.meta.env.DEV ? Promise.resolve({ nodes: [] }) : getJson('/api/admin/nodes/registry'),
  });
  const documentedNodes = (registry?.nodes || []) as Array<{
    host: string;
    alias: string;
    role: string;
    location?: string;
    status?: string;
  }>;
  const registryOnly = documentedNodes.filter(
    (server) =>
      currentHosts.has(server.host) &&
      !visibleNodes.some((node) => nodeInventoryHost(node.address) === server.host),
  );

  const stats = useMemo(() => {
    const total = visibleNodes.length;
    const online = visibleNodes.filter(
      (n) => n.is_connected && n.is_node_online && !n.is_disabled,
    ).length;
    const offline = visibleNodes.filter(
      (n) => (!n.is_connected || !n.is_node_online) && !n.is_disabled,
    ).length;
    const disabled = visibleNodes.filter((n) => n.is_disabled).length;
    const totalUsers = visibleNodes.reduce((acc, n) => acc + (n.users_online ?? 0), 0);
    return { total, online, offline, disabled, totalUsers };
  }, [visibleNodes]);

  const traffic = useMemo(() => {
    const vals = visibleNodes.map((node) => realtimeByUuid[node.uuid]).filter(Boolean);
    const download = vals.reduce((a, n) => a + (n.downloadBytes ?? 0), 0);
    const upload = vals.reduce((a, n) => a + (n.uploadBytes ?? 0), 0);
    return { download, upload, total: download + upload };
  }, [realtimeByUuid, visibleNodes]);

  if (isLoading) {
    return (
      <SkeletonGroup className="space-y-4">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <StatCard loading />
          <StatCard loading />
          <StatCard loading />
          <StatCard loading />
          <StatCard loading />
        </div>
        <div className="flex gap-2">
          <Skeleton count={3} className="h-9 w-24 shrink-0 rounded-lg" />
        </div>
        <Skeleton variant="card" count={2} className="h-32" />
      </SkeletonGroup>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {canManage && (
          <Link className="ops-primary" to="/admin/nodes/new">
            Новый сервер
          </Link>
        )}
        <Link className="ops-refresh" to="/admin/squads">
          Группы доступа
        </Link>
      </div>
      {/* Stats */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5 max-lg:[&>*:last-child:nth-child(odd)]:col-span-2">
        <StatCard
          label={t('admin.remnawave.nodes.stats.total', 'Total')}
          value={stats.total}
          icon={<ServerIcon />}
          tone="accent"
        />
        <StatCard
          label={t('admin.remnawave.nodes.stats.online', 'Online')}
          value={stats.online}
          icon={<HeartbeatIcon />}
          tone="success"
        />
        <StatCard
          label={t('admin.remnawave.nodes.stats.offline', 'Offline')}
          value={stats.offline}
          icon={<WarningCircleIcon />}
          tone="error"
        />
        <StatCard
          label={t('admin.remnawave.nodes.stats.disabled', 'Disabled')}
          value={stats.disabled}
          icon={<PowerIcon />}
          tone="accent"
        />
        <StatCard
          label={t('admin.remnawave.nodes.stats.users', 'Users')}
          value={stats.totalUsers}
          icon={<UsersIcon />}
          tone="accent"
        />
      </div>

      {/* Realtime traffic totals (merged from the former Traffic tab) */}
      {traffic.total > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-1 text-xs text-dark-400">
          <span className="font-medium text-dark-300">
            {t('admin.remnawave.traffic.realtimeTitle', 'Realtime traffic')}
          </span>
          <span className="flex items-center gap-1">
            <DownloadIcon className="h-3 w-3 text-success-400" />
            {formatBytes(traffic.download)}/с
          </span>
          <span className="flex items-center gap-1">
            <UploadIcon className="h-3 w-3 text-accent-400" />
            {formatBytes(traffic.upload)}/с
          </span>
          <span className="text-dark-300">
            {'Σ'} {formatBytes(traffic.total)}/с
          </span>
        </div>
      )}

      {/* Nodes List */}
      <div className="space-y-3">
        {visibleNodes.length === 0 ? (
          <p className="py-8 text-center text-dark-400">
            {t('admin.remnawave.nodes.noNodes', 'No nodes found')}
          </p>
        ) : (
          visibleNodes.map((node) => (
            <NodeCard
              key={node.uuid}
              node={node}
              registryState={
                documentedNodes.find((server) => server.host === nodeInventoryHost(node.address))
                  ?.status
              }
              providerName={
                nodeInventoryHost(node.address) === '45.141.202.248'
                  ? 'RoyaleHosting'
                  : node.address === '88.216.62.135'
                    ? 'Cherry Servers'
                    : node.address === '136.148.220.228'
                      ? 'HostUp'
                      : node.address === '87.251.19.197'
                        ? 'One Cent Host'
                        : providerByUuid[node.uuid]
              }
              isCdnOrigin={registry?.cdn_origin === nodeInventoryHost(node.address)}
              realtime={realtimeByUuid[node.uuid]}
            />
          ))
        )}
      </div>
      {registryOnly.length > 0 && (
        <section className="rounded-xl border border-warning-500/25 bg-warning-500/5 p-4">
          <h3 className="font-semibold text-dark-100">Ноды вне списка Remnawave</h3>
          <p className="mt-1 text-xs text-dark-400">
            Показаны записи документального реестра. Их актуальность и связность требуют проверки.
          </p>
          <div className="mt-3 grid gap-2">
            {registryOnly.map((server) => (
              <Link
                key={server.host}
                to={`/admin/remnawave/nodes/${encodeURIComponent(server.host)}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-dark-800 px-3 py-2 text-sm text-dark-200 hover:text-accent-300"
              >
                <span>
                  {server.alias || server.host} · {server.location || server.host}
                </span>
                <span className="text-xs text-warning-400">
                  {server.status || 'статус не указан'} · открыть ↗
                </span>
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export default function AdminRemnawave() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { capabilities } = usePlatform();

  // State
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = searchParams.get('tab');
  const canEditCatalog = usePermissionStore((state) => state.hasPermission('catalog:manage'));
  const activeTab =
    requested === 'nodes' || (requested === 'balancers' && canEditCatalog) ? requested : 'overview';
  // Queries
  const {
    data: status,
    isError: statusError,
    refetch,
  } = useQuery({
    queryKey: ['admin-remnawave-status'],
    queryFn: adminRemnawaveApi.getStatus,
    refetchInterval: 30000,
  });

  const {
    data: nodesData,
    isLoading: isLoadingNodes,
    isError: nodesError,
    refetch: refreshNodes,
  } = useQuery({
    queryKey: ['admin-remnawave-nodes'],
    queryFn: adminRemnawaveApi.getNodes,
    enabled: activeTab === 'nodes',
    // Fast poll so realtime metrics (RAM, load, speeds) stay live like the panel.
    refetchInterval: 5000,
  });

  const { data: realtimeData } = useQuery({
    queryKey: ['admin-remnawave-realtime'],
    queryFn: adminRemnawaveApi.getNodesRealtime,
    // Realtime carries the provider name + per-node inbound/outbound breakdown
    // that the Nodes tab shows (provider badge + the per-node traffic accordion).
    enabled: activeTab === 'nodes',
    refetchInterval: 10000,
  });

  // Provider name (e.g. "WAICORE") only comes through the realtime stats; map it
  // by node uuid so the Nodes tab can show the provider badge like the panel.
  const providerByUuid = useMemo(() => {
    const map: Record<string, string> = {};
    for (const r of realtimeData ?? []) {
      if (r.providerName) map[r.nodeUuid] = r.providerName;
    }
    return map;
  }, [realtimeData]);

  // Full realtime stats by node uuid — feeds the per-node traffic accordion
  // (inbounds/outbounds) merged into the Nodes tab.
  const realtimeByUuid = useMemo(() => {
    const map: Record<string, NodeRealtimeStats> = {};
    for (const r of realtimeData ?? []) map[r.nodeUuid] = r;
    return map;
  }, [realtimeData]);

  const tabs = [
    {
      id: 'overview' as const,
      label: t('admin.remnawave.tabs.overview', 'Overview'),
      icon: <ChartIcon />,
    },
    { id: 'nodes' as const, label: t('admin.remnawave.tabs.nodes', 'Nodes'), icon: <GlobeIcon /> },
    {
      id: 'balancers' as const,
      label: 'Балансировщики',
      icon: <ServerIcon className="h-5 w-5" />,
    },
  ];

  const isConfigured = !statusError && status?.connection?.status === 'connected';

  return (
    <div className="animate-fade-in">
      {/* Header */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          {/* Show back button only on web, not in Telegram Mini App */}
          {!capabilities.hasBackButton && (
            <button
              onClick={() => navigate('/admin')}
              aria-label="Назад в админ-панель"
              className="flex h-10 w-10 items-center justify-center rounded-xl border border-dark-700 bg-dark-800 transition-colors hover:border-dark-600"
            >
              <BackIcon className="text-dark-400" />
            </button>
          )}
          <div className="hidden rounded-full bg-accent-500/20 p-2 sm:block">
            <RemnawaveIcon className="h-6 w-6 text-accent-400" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-dark-100">
              {t('admin.remnawave.title', 'Remnawave')}
            </h1>
            <p className="text-sm text-dark-400">
              {t('admin.remnawave.subtitle', 'Panel management and statistics')}
            </p>
          </div>
        </div>

        {/* Connection Status Badge */}
        <div
          className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1.5 text-xs ${
            isConfigured ? 'bg-success-500/20 text-success-400' : 'bg-error-500/20 text-error-400'
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${isConfigured ? 'bg-success-400' : 'bg-error-400'}`}
          />
          {isConfigured
            ? t('admin.remnawave.connected', 'Connected')
            : statusError || status
              ? 'Нет связи с панелью'
              : 'Проверяем…'}
        </div>
      </div>

      {/* Configuration Error */}
      {status?.configuration_error && (
        <div className="mb-4 rounded-xl border border-error-500/30 bg-error-500/10 p-4">
          <p className="text-sm text-error-400">{status.configuration_error}</p>
        </div>
      )}

      {/* Tabs */}
      <div className="ops-segment ops-node-tabs mb-6">
        {tabs
          .filter((tab) => tab.id !== 'balancers' || canEditCatalog)
          .map((tab) => (
            <button
              key={tab.id}
              aria-label={tab.label}
              onClick={() => {
                setSearchParams({ tab: tab.id }, { replace: true });
              }}
              aria-pressed={activeTab === tab.id}
              className="flex min-w-0 flex-1 items-center justify-center gap-2"
            >
              {tab.icon}
              <span className="hidden sm:inline">{tab.label}</span>
            </button>
          ))}
      </div>

      {/* Tab Content */}
      {activeTab === 'overview' && <ArcFleetOverview />}

      {(statusError || nodesError || (status && !isConfigured)) && (
        <div role="alert" className="control-row control-card mb-4">
          Состояние нод не подтверждено. Показаны только доступные данные.
          <button
            className="ops-refresh"
            onClick={() => {
              void refetch();
              if (activeTab === 'nodes') void refreshNodes();
            }}
          >
            Повторить
          </button>
        </div>
      )}
      {activeTab === 'nodes' && !nodesError && (isConfigured || isLoadingNodes) && (
        <NodesTab
          nodes={nodesData?.items || []}
          providerByUuid={providerByUuid}
          realtimeByUuid={realtimeByUuid}
          isLoading={isLoadingNodes}
        />
      )}

      {activeTab === 'balancers' && <ArcBalancers />}
    </div>
  );
}
