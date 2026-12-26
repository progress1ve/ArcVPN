const grants: Record<string, string[]> = {
  'overview.read': [
    'stats:read',
    'users:read',
    'payments:read',
    'sales_stats:read',
    'traffic:read',
    'campaigns:read',
    'promocodes:read',
    'settings:read',
  ],
  'subscriptions.manage': ['subscriptions:manage'],
  'support.read': ['tickets:read'],
  'support.reply': ['tickets:reply'],
  'audit.read': ['audit:read'],
  'roles.manage': ['roles:manage'],
  'partners.manage': ['partners:read'],
  'broadcasts.manage': ['broadcasts:read'],
  'settings.manage': ['settings:manage'],
  'campaigns.manage': ['campaigns:manage'],
  'promocodes.manage': ['promocodes:manage'],
  'expenses.manage': ['expenses:manage'],
  'nodes.diagnose': ['remnawave:read', 'servers:read'],
  'nodes.provision': ['nodes:preflight'],
  'catalog.manage': ['catalog:manage'],
};

export function effectivePermissions(input: unknown): string[] {
  if (!Array.isArray(input)) return [];
  return Object.entries(grants).flatMap(([key, values]) =>
    input.includes('*') || input.includes(key) ? values : [],
  );
}

export const roleNames: Record<string, string> = {
  owner: 'Владелец',
  operator: 'Оператор',
  support: 'Поддержка',
  finance: 'Финансы',
  viewer: 'Наблюдатель',
};

export const sections = [
  {
    id: 'people',
    title: 'Пользователи и поддержка',
    items: [
      { name: 'Пользователи', icon: 'users', to: '/admin/users', permission: 'users:read' },
      { name: 'Тикеты', icon: 'ticket', to: '/admin/tickets', permission: 'tickets:read' },
      {
        name: 'Ответы пользователей',
        icon: 'file-text',
        to: '/admin/feedback',
        permission: 'users:read',
      },
      {
        name: 'Гостевые ссылки',
        icon: 'user-check',
        to: '/admin/friend-subscriptions',
        permission: 'subscriptions:manage',
      },
    ],
  },
  {
    id: 'metrics',
    title: 'Финансы и аналитика',
    items: [
      { name: 'Платежи', icon: 'credit-card', to: '/admin/payments', permission: 'payments:read' },
      {
        name: 'Продажи',
        icon: 'trending',
        to: '/admin/sales-stats',
        permission: 'sales_stats:read',
      },
      {
        name: 'Прибыль и расходы',
        icon: 'wallet',
        to: '/admin/profit',
        permission: 'sales_stats:read',
      },
      { name: 'Статистика', icon: 'bar-chart', to: '/admin/dashboard', permission: 'stats:read' },
      { name: 'Трафик', icon: 'activity', to: '/admin/traffic-usage', permission: 'traffic:read' },
    ],
  },
  {
    id: 'growth',
    title: 'Привлечение',
    items: [
      {
        name: 'Кампании и промокоды',
        icon: 'megaphone',
        to: '/admin/marketing',
        permission: 'campaigns:read',
      },
      {
        name: 'Реферальная сеть',
        icon: 'network',
        to: '/admin/referral-network',
        permission: 'stats:read',
      },
      { name: 'Партнёры', icon: 'handshake', to: '/admin/partners', permission: 'partners:read' },
      { name: 'Рассылки', icon: 'send', to: '/admin/broadcasts', permission: 'broadcasts:read' },
    ],
  },
  {
    id: 'system',
    title: 'Система и доступ',
    items: [
      {
        name: 'Ноды и нагрузка',
        icon: 'remnawave',
        to: '/admin/remnawave?tab=nodes',
        permission: 'remnawave:read',
      },
      {
        name: 'Тарифы и настройки',
        icon: 'settings',
        to: '/admin/settings',
        permission: 'settings:read',
      },
      { name: 'Журнал событий', icon: 'scroll', to: '/admin/audit-log', permission: 'audit:read' },
      { name: 'Роли и права', icon: 'shield', to: '/admin/roles', permission: 'roles:manage' },
    ],
  },
] as const;

export const destinations = [
  ...sections.flatMap(
    (section) => [...section.items] as (typeof sections)[number]['items'][number][],
  ),
  { name: 'Новый сервер', to: '/admin/nodes/new', permission: 'nodes:preflight' },
  { name: 'Промокоды', to: '/admin/marketing?tab=promocodes', permission: 'promocodes:read' },
  { name: 'Удержание и отток', to: '/admin/dashboard?section=retention', permission: 'stats:read' },
  {
    name: 'Возвраты',
    to: '/admin/payments?period=all&status=refunded',
    permission: 'payments:read',
  },
  { name: 'Истекающие подписки', to: '/admin/users?status=expiring', permission: 'users:read' },
];
export const routePermissions = new Map([
  ...destinations.map(({ to, permission }): [string, string] => [to.split('?')[0], permission]),
  ['/admin/traffic', 'traffic:read'],
  ['/admin/squads', 'remnawave:read'],
]);
