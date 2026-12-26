import { getTelegramInitData } from '@/utils/telegramInitData';

// Keep the verified Mini App identity consistent on every admin endpoint, including uploads.
export function adminFetch(path: string, init?: RequestInit) {
  if (!path.startsWith('/api/admin/')) return fetch(path, init);
  const identity = getTelegramInitData();
  if (!identity) return fetch(path, init);
  const headers = new Headers(init?.headers);
  headers.set('X-Telegram-Init-Data', identity);
  return fetch(path, { ...init, headers, redirect: 'error' });
}
