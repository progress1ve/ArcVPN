import '@/styles/controls.css';
import { lazy, Suspense, useEffect, useState } from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import Twemoji from 'react-twemoji';
import { PlatformProvider } from '@/platform/PlatformProvider';
import { ThemeColorsProvider } from '@/providers/ThemeColorsProvider';
import { WebSocketProvider } from '@/providers/WebSocketProvider';
import { ToastProvider } from '@/components/Toast';
import { TooltipProvider } from '@/components/primitives/Tooltip';
import Layout from '@/components/layout/Layout';
import AdminPanel from '@/pages/AdminPanel';
import { BackIcon } from '@/components/icons';
import { useAuthStore } from '@/store/auth';
import { usePermissionStore } from '@/store/permissions';
import { effectivePermissions, roleNames, routePermissions } from './navigation';
import { AdminAudit, AdminRoles, AdminSettings } from './AdminControls';
import { access, login, resetOverview, resetReferralNetwork } from './api';
import { ArcVpnLogo } from '@/components/ArcVpnLogo';

const AdminDashboard = lazy(() => import('@/pages/AdminDashboard'));
const AdminUsers = lazy(() => import('@/pages/AdminUsers'));
const AdminFriendSubscriptions = lazy(() => import('@/pages/AdminFriendSubscriptions'));
const ArcUserProfile = lazy(() => import('./ArcUserProfile'));
const ArcFeedback = lazy(() => import('./ArcFeedback'));
const ReferralNetwork = lazy(() => import('@/pages/ReferralNetwork'));
const AdminPayments = lazy(() => import('@/pages/AdminPayments'));
const AdminSalesStats = lazy(() => import('@/pages/AdminSalesStats'));
const AdminProfit = lazy(() => import('@/pages/AdminProfit'));
const ArcTraffic = lazy(() => import('./ArcTraffic'));
const ArcSupport = lazy(() => import('./ArcSupport'));
const AdminRemnawave = lazy(() => import('@/pages/AdminRemnawave'));
const ArcNodeDetail = lazy(() => import('@/pages/ArcNodeDetail'));
const ArcNodePreflight = lazy(() => import('@/pages/ArcNodePreflight'));
const AdminRemnawaveSquadDetail = lazy(() => import('@/pages/AdminRemnawaveSquadDetail'));
const AdminSquads = lazy(() => import('@/pages/AdminSquads'));
const ArcMarketing = lazy(() => import('./ArcMarketing'));
const ArcPartners = lazy(() => import('./ArcPartners'));
const ArcBroadcasts = lazy(() => import('./ArcBroadcasts'));

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});
try {
  sessionStorage.setItem(
    'cabinet_branding',
    JSON.stringify({ name: 'ArcVPN', logo_url: null, logo_letter: 'A', has_custom_logo: false }),
  );
  localStorage.removeItem('cabinet_branding');
} catch {
  // Storage can be unavailable in hardened webviews; upstream fallbacks still apply.
}

function seedSession(result: Awaited<ReturnType<typeof access>>) {
  const role = String(result.role || '');
  const permissions = effectivePermissions(result.permissions);
  if (!result.ok || !permissions.length) throw new Error('admin_forbidden');
  queryClient.clear();
  resetOverview();
  resetReferralNetwork();
  useAuthStore.setState({
    isAuthenticated: true,
    isLoading: false,
    isAdmin: true,
    accessToken: null,
    user: {
      id: 0,
      telegram_id: 0,
      username: role,
      first_name: roleNames[role] || 'Администратор',
      last_name: null,
    } as never,
  });
  usePermissionStore.setState({
    permissions,
    roles: [role],
    roleLevel: role === 'owner' ? 999 : 0,
    isLoaded: true,
  });
}

const adminColors = {
  accent: '#2e64ed',
  darkBackground: '#000000',
  darkSurface: '#161619',
  darkText: '#f7f9ff',
  darkTextSecondary: '#a7afc1',
};

function Login({ onSuccess }: { onSuccess: () => void }) {
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  return (
    <main className="admin-entry">
      <form
        className="admin-login"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError('');
          try {
            await login(password);
            seedSession(await access());
            onSuccess();
          } catch {
            setError('Неверный пароль или сервер недоступен');
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="admin-wordmark text-dark-50">
          <ArcVpnLogo className="h-9 w-9" />
          ArcVPN
        </div>
        <h1 className="mb-3 text-dark-50">Вход в админ-панель</h1>
        <p className="mb-8 text-sm text-dark-400">Используйте административный пароль.</p>
        <label className="mb-2 block text-sm font-medium text-dark-300" htmlFor="admin-password">
          Пароль
        </label>
        <input
          id="admin-password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          className="text-dark-100"
          aria-invalid={Boolean(error)}
          aria-describedby={error ? 'login-error' : undefined}
        />
        {error && (
          <p id="login-error" role="alert" className="mt-3 text-sm text-error-400">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy || !password}>
          {busy ? 'Проверяем…' : 'Войти'}
        </button>
        <a
          className="text-[13px] text-dark-400 hover:text-dark-100"
          href="https://github.com/progress1ve/ArcVPN/tree/main/admin_webapp"
          target="_blank"
          rel="noreferrer"
        >
          Лицензия и исходники
        </a>
      </form>
    </main>
  );
}

function Unavailable({ denied = false }: { denied?: boolean }) {
  return (
    <div className="py-20 text-center">
      <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-xl border border-dark-700 bg-dark-800 text-accent-100">
        <ArcVpnLogo className="h-8 w-8" />
      </div>
      <h1 className="text-xl font-bold text-dark-100">
        {denied ? 'Нет доступа к разделу' : 'Страница не найдена'}
      </h1>
      <p className="mt-2 text-sm text-dark-400">
        <Link className="text-accent-400" to="/admin">
          Вернуться на главную
        </Link>
      </p>
    </div>
  );
}

function AdminRoutes() {
  const path = useLocation()
    .pathname.toLowerCase()
    .split('/')
    .slice(0, 3)
    .join('/')
    .replace(/\/$/, '');
  const required = routePermissions.get(path === '/admin/nodes' ? '/admin/nodes/new' : path);
  const allowed = usePermissionStore(
    (state) =>
      path === '/admin' ||
      !path.startsWith('/admin/') ||
      (!!required && state.hasPermission(required)),
  );
  if (!allowed)
    return (
      <Layout>
        <Unavailable denied />
      </Layout>
    );
  return (
    <>
      <Layout>
        <Suspense
          fallback={
            <p role="status" className="p-5 text-dark-400">
              Загрузка раздела…
            </p>
          }
        >
          <Routes>
            <Route path="/admin" element={<AdminPanel />} />
            <Route path="/admin/dashboard" element={<AdminDashboard />} />
            <Route path="/admin/users" element={<AdminUsers />} />
            <Route path="/admin/friend-subscriptions" element={<AdminFriendSubscriptions />} />
            <Route path="/admin/users/:id" element={<ArcUserProfile />} />
            <Route path="/admin/feedback" element={<ArcFeedback />} />
            <Route path="/admin/referral-network" element={<ReferralNetwork />} />
            <Route path="/admin/marketing" element={<ArcMarketing />} />
            <Route path="/admin/partners" element={<ArcPartners />} />
            <Route path="/admin/broadcasts" element={<ArcBroadcasts />} />
            <Route path="/admin/payments" element={<AdminPayments />} />
            <Route path="/admin/sales-stats" element={<AdminSalesStats />} />
            <Route path="/admin/profit" element={<AdminProfit />} />
            <Route path="/admin/traffic" element={<ArcTraffic />} />
            <Route path="/admin/traffic-usage" element={<ArcTraffic />} />
            <Route path="/admin/tickets" element={<ArcSupport />} />
            <Route path="/admin/tickets/:ticketId" element={<ArcSupport />} />
            <Route path="/admin/remnawave" element={<AdminRemnawave />} />
            <Route
              path="/admin/nodes/new"
              element={
                <div className="space-y-4 pb-12">
                  <Link to="/admin/remnawave?tab=nodes" className="ops-return">
                    <BackIcon />
                    Ноды
                  </Link>
                  <h1 className="text-2xl font-semibold text-dark-50">Новый сервер</h1>
                  <ArcNodePreflight initialOpen />
                </div>
              }
            />
            <Route path="/admin/remnawave/nodes/:host" element={<ArcNodeDetail />} />
            <Route path="/admin/squads" element={<AdminSquads />} />
            <Route path="/admin/remnawave/squads/:uuid" element={<AdminRemnawaveSquadDetail />} />
            <Route path="/admin/audit-log" element={<AdminAudit />} />
            <Route path="/admin/roles" element={<AdminRoles />} />
            <Route path="/admin/settings" element={<AdminSettings />} />
            <Route path="/admin/*" element={<Unavailable />} />
            <Route path="*" element={<Navigate to="/admin" replace />} />
          </Routes>
        </Suspense>
      </Layout>
    </>
  );
}

export function ArcAdminRoot() {
  const [state, setState] = useState<'loading' | 'ready' | 'login'>('loading');
  useEffect(() => {
    access()
      .then((result) => {
        seedSession(result);
        setState('ready');
      })
      .catch(() => setState('login'));
  }, []);
  useEffect(() => {
    if (state !== 'ready') return;
    let live = true;
    let pending = false;
    const refresh = async () => {
      if (pending || document.hidden) return;
      pending = true;
      try {
        const next = await access();
        if (!live) return;
        const current = usePermissionStore.getState();
        if (
          next.role !== current.roles[0] ||
          effectivePermissions(next.permissions).join() !== current.permissions.join()
        ) {
          seedSession(next);
          setRevision((r) => r + 1);
        }
      } catch (error) {
        if (live && (error as { data?: { error?: string } }).data?.error === 'admin_unauthorized') {
          queryClient.clear();
          resetOverview();
          resetReferralNetwork();
          usePermissionStore.getState().reset();
          setState('login');
        }
      } finally {
        pending = false;
      }
    };
    const timer = window.setInterval(refresh, 60000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      live = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [state]);
  const [revision, setRevision] = useState(0);
  if (state === 'loading')
    return <div className="admin-entry text-sm text-dark-400">Загрузка ArcVPN Admin…</div>;
  if (state === 'login') return <Login onSuccess={() => setState('ready')} />;
  return <AdminRoutes key={revision} />;
}

export default function Root() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <PlatformProvider>
          <ThemeColorsProvider defaults={adminColors}>
            <TooltipProvider>
              <ToastProvider>
                <WebSocketProvider>
                  <Twemoji options={{ className: 'twemoji', folder: 'svg', ext: '.svg' }}>
                    <ArcAdminRoot />
                  </Twemoji>
                </WebSocketProvider>
              </ToastProvider>
            </TooltipProvider>
          </ThemeColorsProvider>
        </PlatformProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
