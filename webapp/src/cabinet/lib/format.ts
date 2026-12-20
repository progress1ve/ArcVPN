import { daysLeft, daysWord, formatBytes, plural } from '../../lib/format'
import type { Access, Product } from './contracts'

export const products: Record<Product, string> = {
  economy: 'Эконом',
  standard: 'Стандарт',
  family: 'Семейный',
}
export const terms = [1, 3, 6, 12]
export const quotas = [0, 15, 30, 45, 75, 115, 175, 225, 500]
export const monthLabel = (n: number) => n + ' ' + plural(n, 'месяц', 'месяца', 'месяцев')
export const dayLabel = (n: number) => n + ' ' + daysWord(n)
export const deviceLabel = (n: number) => n + ' ' + plural(n, 'устройство', 'устройства', 'устройств')
export const money = (cents: number) =>
  (cents / 100).toLocaleString('ru-RU', {
    minimumFractionDigits: cents % 100 ? 2 : 0,
    maximumFractionDigits: 2,
  }) + '\u00a0₽'

export function dateFromServer(value: string) {
  const withZone = /Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z'
  return new Date(withZone.replace(' ', 'T'))
}

export const calendar = (date: Date, short = false) =>
  Number.isFinite(date.getTime())
    ? date
        .toLocaleDateString('ru-RU', { day: 'numeric', month: short ? 'short' : 'long', year: 'numeric' })
        .replace(/\sг\.$/, '')
    : '—'

export function subscription(keys: Access[]) {
  const active = keys.find((k) => k.is_active)
  const primary = active || keys[0]
  const link = keys.find((k) => k.is_active && k.has_sub) || keys.find((k) => k.has_sub)
  const expires = primary?.expires_at_unix
  const days = active ? daysLeft(expires) : 0
  const remaining =
    primary?.lte_remaining_bytes ?? primary?.lte_quota_gb * 1024 ** 3 - primary?.lte_used_bytes
  const lte =
    !active || !Number.isFinite(remaining)
      ? '—'
      : formatBytes(Math.max(0, remaining)).replace('.0 ГБ', ' ГБ').replace('.', ',')
  return {
    active: Boolean(active),
    primary,
    link,
    days,
    lte,
    date: expires ? calendar(new Date(expires * 1000)) : '',
    shortDate: expires ? calendar(new Date(expires * 1000), true) : '',
  }
}

export function readSession<T>(key: string, ttl: number): T | null {
  try {
    const value = JSON.parse(localStorage.getItem(key) || 'null')
    const age = Date.now() - Number(value?.savedAt ?? value?.requestedAt)
    if (value && age >= 0 && age < ttl) return value
    localStorage.removeItem(key)
  } catch {
    /* The browser may block persistent storage. */
  }
  return null
}

export function saveSession(key: string, value: unknown) {
  try {
    if (value == null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(value))
  } catch {
    /* The current session stays usable without storage. */
  }
}
