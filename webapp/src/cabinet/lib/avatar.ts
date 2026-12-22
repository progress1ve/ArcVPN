import { getUser } from '../../lib/telegram'

export function getTelegramPhoto(): string | null {
  const url = getUser()?.photo_url
  return typeof url === 'string' && /^https:\/\//.test(url) ? url : null
}
