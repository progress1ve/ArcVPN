import './app.css'
import { initTelegram, tg } from './lib/telegram.js'

const target = document.getElementById('app')
const query = new URLSearchParams(location.search)
const useCabinet = /^\/app(?:\/|$)/.test(location.pathname)
  && !location.pathname.startsWith('/app/admin')
  && !(import.meta.env.DEV && query.has('landing'))
  && !['blue', 'mono', 'legacy'].includes(query.get('design'))

async function start() {
  initTelegram(useCabinet ? '#050608' : undefined)
  if (useCabinet) {
    document.documentElement.classList.add('cabinet-mode')
    document.title = 'ArcVPN — личный кабинет'
    document.querySelector('meta[name="theme-color"]').content = '#050608'
    document.querySelector('meta[name="viewport"]').content = 'width=device-width, initial-scale=1, viewport-fit=cover'
    document.querySelector('meta[name="description"]').content = 'Личный кабинет ArcVPN. Подписка, устройства, тарифы, трафик и поддержка.'
    if (tg?.initData) target.setAttribute('data-telegram', '')
    target.setAttribute('aria-busy', 'true')
    const { mountCabinet } = await import('./cabinet/index.tsx')
    target.removeAttribute('aria-busy')
    return mountCabinet(target)
  }
  const { default: Root } = await import('./Root.svelte')
  return new Root({ target })
}

start().catch(() => {
  target.removeAttribute('aria-busy')
  const retry = document.createElement('button')
  retry.className = 'cabinet-retry'
  retry.textContent = 'Не удалось загрузить ArcVPN. Повторить'
  retry.onclick = () => location.reload()
  target.replaceChildren(retry)
})
