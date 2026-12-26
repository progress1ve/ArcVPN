import { useEffect, useState, type CSSProperties } from 'react';
import { useLocation, Link } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { motion, useReducedMotion } from 'framer-motion';
import { Home24Regular, ChartMultiple24Regular, People24Regular, Payment24Regular, Headset24Regular } from '@fluentui/react-icons';
import { usePermissionStore } from '@/store/permissions';

import { useAuthStore } from '@/store/auth';
import { useHaptic } from '@/platform';
import { useTelegramSDK } from '@/hooks/useTelegramSDK';
import { useHeaderHeight } from '@/hooks/useHeaderHeight';
import { useTheme } from '@/hooks/useTheme';
import { useBranding } from '@/hooks/useBranding';
import { useFeatureFlags } from '@/hooks/useFeatureFlags';
import { useScrollRestoration } from '@/hooks/useScrollRestoration';
import { resetVirtualKeyboard } from '@/hooks/useVirtualKeyboard';
import { themeColorsApi } from '@/api/themeColors';
import { isLogoPreloaded } from '@/api/branding';
import { cn } from '@/lib/utils';

import WebSocketNotifications from '@/components/WebSocketNotifications';
import CampaignBonusNotifier from '@/components/CampaignBonusNotifier';
import SuccessNotificationModal from '@/components/SuccessNotificationModal';
import { PromptDialogHost } from '@/components/PromptDialogHost';
import LanguageSwitcher from '@/components/LanguageSwitcher';
import TicketNotificationBell from '@/components/TicketNotificationBell';
import { AdminSearch } from '@/arcvpn/AdminSearch';
import { Search24Regular } from '@fluentui/react-icons';
import ArcSupportBell from '@/arcvpn/ArcSupportBell';
import { ArcVpnLogo } from '@/components/ArcVpnLogo';
import {
  SubscriptionIcon,
  GiftIcon,
  HomeIcon,
  CreditCardIcon,
  ChatIcon,
  UserIcon,
  UsersIcon,
  InfoIcon,
  LogoutIcon,
  SunIcon,
  MoonIcon,
} from '@/components/icons';

import { MobileBottomNav } from './MobileBottomNav';
import { isMobileNavScreen, mobileNavItems } from './mobileNavRoutes';
import { AppHeader } from './AppHeader';
import { ShellHeader } from './ShellHeader';
import { useBackgroundConsumer } from '@/components/backgrounds/BackgroundHost';

interface AppShellProps {
  children: React.ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const { t } = useTranslation();
  const location = useLocation();
  const logout = useAuthStore((state) => state.logout);
  const { isFullscreen, safeAreaInset, contentSafeAreaInset, platform, isMobile } =
    useTelegramSDK();
  const { mobileCss: headerHeight } = useHeaderHeight();
  const haptic = useHaptic();
  const { toggleTheme, isDark } = useTheme();

  // Extracted hooks
  const { appName, logoLetter, hasCustomLogo, logoUrl } = useBranding();
  const { referralEnabled, wheelEnabled, hasContests, hasPolls, giftEnabled } = useFeatureFlags();
  useScrollRestoration();
  // Анимированный фон рендерит BackgroundHost в App (не перемонтируется при
  // смене роута) — здесь только регистрируем, что на этом роуте он нужен.
  useBackgroundConsumer();

  // Theme toggle visibility
  const { data: enabledThemes } = useQuery({
    queryKey: ['enabled-themes'],
    queryFn: themeColorsApi.getEnabledThemes,
    staleTime: 1000 * 60 * 5,
  });
  const canToggleTheme = enabledThemes?.dark && enabledThemes?.light;

  // Only apply fullscreen UI adjustments on mobile Telegram (iOS/Android)
  const isMobileFullscreen = isFullscreen && isMobile;

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Смена экрана закрывает сигнал «клавиатура открыта» (useVirtualKeyboard):
  // поле с фокусом размонтировано, blur не приходит, и прижатые к низу элементы
  // иначе остаются спрятанными.
  // biome-ignore lint/correctness/useExhaustiveDependencies: путь нужен как триггер — сброс на каждой смене экрана
  useEffect(() => {
    resetVirtualKeyboard();
  }, [location.pathname]);

  // Нижняя панель живёт только на экранах своих кнопок; на остальных её нет и
  // место под неё не резервируется (data-mobile-nav="off" → --mobile-nav-clearance).
  const navItems = mobileNavItems({ wheelEnabled, referralEnabled });
  const showMobileNav = isMobileNavScreen(location.pathname, navItems);

  // Desktop navigation — labels always visible (no hover-reveal gimmick)
  const customerDesktopNav = [
    { path: '/', label: t('nav.dashboard'), icon: HomeIcon },
    { path: '/subscriptions', label: t('nav.subscription'), icon: SubscriptionIcon },
    { path: '/balance', label: t('nav.balance'), icon: CreditCardIcon },
    ...(referralEnabled ? [{ path: '/referral', label: t('nav.referral'), icon: UsersIcon }] : []),
    ...(giftEnabled ? [{ path: '/gift', label: t('nav.gift'), icon: GiftIcon }] : []),
    { path: '/support', label: t('nav.support'), icon: ChatIcon },
    { path: '/info', label: t('nav.info'), icon: InfoIcon },
    { path: '/profile', label: t('nav.profile'), icon: UserIcon },
  ];
  const adminPage = location.pathname.startsWith('/admin');
  const hasPermission = usePermissionStore((state) => state.hasPermission);
  const reduceMotion = useReducedMotion();
  const [searchOpen, setSearchOpen] = useState(false);
  useEffect(() => {
    if (!adminPage) return;
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setSearchOpen(open => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [adminPage]);
  useEffect(() => setSearchOpen(false), [location.key]);
  const desktopNav = adminPage ? [
    { path: '/admin', label: 'Главная', icon: Home24Regular, permission: '' },
    { path: '/admin/dashboard', label: 'Статистика', icon: ChartMultiple24Regular, permission: 'stats:read' },
    { path: '/admin/users', label: 'Пользователи', icon: People24Regular, permission: 'users:read' },
    { path: '/admin/payments', label: 'Платежи', icon: Payment24Regular, permission: 'payments:read' },
    { path: '/admin/tickets', label: 'Тикеты', icon: Headset24Regular, permission: 'tickets:read' },
  ].filter((item) => !item.permission || hasPermission(item.permission)) : customerDesktopNav;

  const isActive = (path: string) => {
    if (path === '/' || path === '/admin') return location.pathname === path;
    return location.pathname.startsWith(path);
  };

  const handleNavClick = () => {
    haptic.impact('light');
  };

  // The compact dock keeps the accessible name on the link.
  const renderNavLink = (
    path: string,
    label: string,
    Icon: React.ComponentType<{ className?: string }>,
    mobile = false,
  ) => {
    const active = isActive(path);
    return (
      <Link
        key={path}
        to={path}
        onClick={handleNavClick}
        aria-label={label}
        title={mobile ? label : undefined}
        aria-current={active ? 'page' : undefined}
        className={cn(
          'relative flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-[13px] font-medium transition-colors duration-200',
          active ? 'text-dark-50' : 'text-dark-400 hover:bg-dark-800/60 hover:text-dark-100',
        )}
      >
        {active && (
          <motion.span
            layoutId={mobile ? 'mobile-admin-active' : 'desktop-nav-active'}
            className={cn(
              'absolute inset-0 rounded-full shadow-sm',
              adminPage ? 'admin-nav-highlight' : 'bg-dark-700/80 ring-1 ring-dark-600/40',
            )}
            transition={
              reduceMotion ? { duration: 0 } : adminPage
                ? { duration: 0.265, ease: [0.2, 0.8, 0.25, 1] }
                : { type: 'spring', stiffness: 500, damping: 35 }
            }
          />
        )}
        <Icon className="relative h-4 w-4 shrink-0" />
        {!mobile && <span className="relative whitespace-nowrap">{label}</span>}
      </Link>
    );
  };

  // headerHeight comes from useHeaderHeight() — accounts for TG safe area in fullscreen

  return (
    <div className="min-h-viewport" data-mobile-nav={showMobileNav ? 'on' : 'off'}>
      {/* Global components */}
      <WebSocketNotifications />
      <CampaignBonusNotifier />
      <SuccessNotificationModal />
      <PromptDialogHost />

      {/* Desktop Header */}
      <ShellHeader>
        {/* 3-зонный grid: лого | капсула | действия. Колонки 1fr_auto_1fr держат
            капсулу строго по центру вьюпорта НЕЗАВИСИМО от ширины лого/действий,
            а действия — у правого края. Поэтому ничего не «скачет» при переходах
            (в т.ч. в админку): смена ширины в одной зоне не двигает другие. */}
          {/* Logo */}
          <Link
            to={location.pathname.startsWith('/admin') ? '/admin' : '/'}
            className="flex shrink-0 items-center gap-2.5 justify-self-start"
            onClick={handleNavClick}
          >
            <div className={cn(
              'relative flex h-8 w-8 flex-shrink-0 items-center justify-center overflow-hidden',
              !location.pathname.startsWith('/admin') && 'rounded-lg bg-dark-800',
            )}>
              {location.pathname.startsWith('/admin') ? (
                <ArcVpnLogo className="h-7 w-7 text-dark-50" />
              ) : (
                <span
                  className={cn(
                    'absolute text-sm font-bold text-accent-400 transition-opacity duration-200',
                    hasCustomLogo && isLogoPreloaded() ? 'opacity-0' : 'opacity-100',
                  )}
                >
                  {logoLetter}
                </span>
              )}
              {!location.pathname.startsWith('/admin') && hasCustomLogo && logoUrl && (
                <img
                  src={logoUrl}
                  alt={appName || 'Logo'}
                  className={cn(
                    'absolute h-full w-full object-contain transition-opacity duration-200',
                    isLogoPreloaded() ? 'opacity-100' : 'opacity-0',
                  )}
                />
              )}
            </div>
            <span className="text-lg font-semibold tracking-tight text-dark-100">
              {appName || 'ArcVPN'}
            </span>
          </Link>

          {/* Navigation — единая «капсула» (segmented control): все пункты видны
              всегда, без скролла/сжатия/сворачивания. Центрируется средней
              колонкой grid (justify-self-center), а не auto-margin'ами. */}
          {desktopNav.length > 0 ? (
            <nav
              className={adminPage ? 'admin-navigation' : 'flex items-center gap-0.5 justify-self-center rounded-full border border-dark-800/70 bg-dark-900/50 p-1 shadow-sm backdrop-blur-sm'}
              aria-label={adminPage ? 'Разделы панели' : undefined}
            >
              {desktopNav.map((item) => renderNavLink(item.path, item.label, item.icon))}
            </nav>
          ) : <div />}

          {/* Right side actions — правая колонка grid, прижата к краю, не сжимается */}
          <div className="flex shrink-0 items-center gap-2 justify-self-end">
            {adminPage ? <>
              <button className="ops-search-open" aria-label="Поиск по панели" title="Поиск (Ctrl / ⌘ K)" onClick={() => setSearchOpen(true)}><Search24Regular /></button>
              <ArcSupportBell />
            </> : (
              <>
                <button
                  onClick={() => {
                    haptic.impact('light');
                    toggleTheme();
                  }}
                  className={cn(
                    'rounded-xl border border-dark-700/50 bg-dark-800/50 p-2 text-dark-400 transition-colors duration-200 hover:bg-dark-700 hover:text-accent-400',
                    !canToggleTheme && 'hidden',
                  )}
                  aria-label={
                    isDark ? t('theme.light') || 'Light mode' : t('theme.dark') || 'Dark mode'
                  }
                  title={isDark ? t('theme.light') || 'Light mode' : t('theme.dark') || 'Dark mode'}
                >
                  {isDark ? <MoonIcon className="h-5 w-5" /> : <SunIcon className="h-5 w-5" />}
                </button>
                <TicketNotificationBell isAdmin={false} />
                <LanguageSwitcher />
                <button
                  onClick={() => {
                    haptic.impact('light');
                    logout();
                  }}
                  className="rounded-xl border border-dark-700/50 bg-dark-800/50 p-2 text-dark-400 transition-colors duration-200 hover:bg-dark-700 hover:text-accent-400"
                  title={t('nav.logout')}
                >
                  <LogoutIcon className="h-5 w-5" />
                </button>
              </>
            )}
          </div>
      </ShellHeader>

      {/* Mobile Header */}
      <AppHeader
        mobileMenuOpen={mobileMenuOpen}
        setMobileMenuOpen={setMobileMenuOpen}
        onCommandPaletteOpen={() => setSearchOpen(true)}
        headerHeight={headerHeight}
        isFullscreen={isMobileFullscreen}
        safeAreaInset={safeAreaInset}
        contentSafeAreaInset={contentSafeAreaInset}
        telegramPlatform={platform}
        wheelEnabled={wheelEnabled}
        referralEnabled={referralEnabled}
        hasContests={hasContests}
        hasPolls={hasPolls}
        giftEnabled={giftEnabled}
      />

      {/* Desktop spacer */}
      <div className={adminPage ? 'hidden h-20 lg:block' : 'hidden h-14 lg:block'} />

      {/* Mobile spacer */}
      <div className="lg:hidden" style={{ height: headerHeight }} />

      {/* Main content */}
      {/* Боковые отступы не меньше вырезов (альбомная ориентация iPhone); снизу —
          просвет под панелью: фиксированные 112px в standalone iOS не хватало,
          и низ контента уходил под неё. */}
      <main style={adminPage ? { '--ops-mobile-header': headerHeight } as CSSProperties : undefined}
        className={cn(adminPage && 'admin-workspace', "mx-auto max-w-6xl py-6 pb-[calc(var(--mobile-nav-clearance)+0.5rem)] pl-[max(1rem,env(safe-area-inset-left,0px))] pr-[max(1rem,env(safe-area-inset-right,0px))] lg:px-6 lg:pb-8")}>
        {children}
      </main>

      {/* Mobile Bottom Navigation — только на экранах её кнопок */}
      {adminPage && searchOpen && <AdminSearch close={() => setSearchOpen(false)} />}
      {adminPage && !mobileMenuOpen && !location.pathname.startsWith('/admin/tickets/') && (
        <nav className="ops-dock" aria-label="Разделы панели">
          {desktopNav.map((item) => renderNavLink(item.path, item.label, item.icon, true))}
        </nav>
      )}
      {showMobileNav && <MobileBottomNav items={navItems} isMenuOpen={mobileMenuOpen} />}
    </div>
  );
}
