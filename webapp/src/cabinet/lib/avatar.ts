import { getUser } from '../../lib/telegram'

let preload: HTMLImageElement | undefined

export function getTelegramPhoto(): string | null {
  const url = getUser()?.photo_url
  return typeof url === 'string' && /^https:\/\//.test(url) ? url : null
}

// Start alongside the cabinet bundle. Keep only the current WebView's image in memory.
export function preloadTelegramPhoto() {
  const url = getTelegramPhoto()
  if (!url) return
  preload = new Image()
  preload.referrerPolicy = 'no-referrer'
  preload.src = url
}

export function isTelegramPhotoReady(url: string) {
  return preload?.getAttribute('src') === url && preload.complete && preload.naturalWidth > 0
}
