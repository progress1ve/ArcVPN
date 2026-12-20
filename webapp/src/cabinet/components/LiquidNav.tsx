import { useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { Gift, Headset, House, User } from '@phosphor-icons/react'
import { haptic, selectionHaptic } from '../../lib/telegram'
import type { Tab } from '../lib/contracts'

const tabs = [
  { id: 'home', title: 'Главная', Icon: House },
  { id: 'friends', title: 'Друзья', Icon: Gift },
  { id: 'support', title: 'Поддержка', Icon: Headset },
  { id: 'profile', title: 'Профиль', Icon: User },
] as const

type Gesture = {
  id: number
  start: number
  timer: number
  picked: number
  dragging: boolean
  vertical: boolean
}

export function LiquidNav({ value, change }: { value: Tab; change: (tab: Tab) => void }) {
  const root = useRef<HTMLElement>(null)
  const gesture = useRef<Gesture | null>(null)
  const [hover, setHover] = useState(-1)
  const selected = Math.max(
    0,
    tabs.findIndex((t) => value === t.id),
  )
  const active = hover < 0 ? selected : hover

  function reset() {
    clearTimeout(gesture.current?.timer)
    gesture.current = null
    const nav = root.current
    nav?.classList.remove('is-lifted')
    nav?.style.removeProperty('--drag')
    setHover(-1)
  }

  useLayoutEffect(() => {
    const nav = root.current!
    const observer = new ResizeObserver(() => {
      if (gesture.current) reset()
    })
    observer.observe(nav)
    window.addEventListener('blur', reset)
    return () => {
      observer.disconnect()
      window.removeEventListener('blur', reset)
      clearTimeout(gesture.current?.timer)
    }
  }, [])

  function position(point: number, vertical: boolean) {
    const track = root.current!.querySelector('.nav-track')!.getBoundingClientRect()
    const size = (vertical ? track.height : track.width) / tabs.length
    const raw = point - (vertical ? track.top : track.left) - size / 2
    const limit = size * (tabs.length - 1)
    const offset = raw < 0 ? raw * 0.35 : raw > limit ? limit + (raw - limit) * 0.35 : raw
    const picked = Math.max(0, Math.min(tabs.length - 1, Math.round(raw / size)))
    return { offset: Math.max(-size / 3, Math.min(limit + size / 3, offset)), picked }
  }

  function lift(point: number) {
    const g = gesture.current
    if (!g) return
    const nav = root.current!
    const { picked, offset } = position(point, g.vertical)
    if (!g.dragging) {
      clearTimeout(g.timer)
      g.dragging = true
      nav.classList.add('is-lifted')
      haptic('light')
    }
    if (picked !== g.picked) {
      for (let i = 0; i < Math.abs(picked - g.picked); i++) selectionHaptic()
      g.picked = picked
    }
    setHover(picked)
    nav.style.setProperty('--drag', offset + 'px')
  }

  function down(e: PointerEvent<HTMLElement>) {
    if (!e.isPrimary || e.button !== 0 || gesture.current) return
    const vertical = matchMedia('(min-width:900px)').matches
    const start = vertical ? e.clientY : e.clientX
    gesture.current = {
      id: e.pointerId,
      vertical,
      start,
      picked: position(start, vertical).picked,
      dragging: false,
      timer: window.setTimeout(() => lift(start), 170),
    }
    e.currentTarget.setPointerCapture(e.pointerId)
  }

  function move(e: PointerEvent<HTMLElement>) {
    const g = gesture.current
    if (!g || g.id !== e.pointerId) return
    const point = g.vertical ? e.clientY : e.clientX
    if (g.dragging || Math.abs(point - g.start) > 6) lift(point)
  }

  function finish(e: PointerEvent<HTMLElement>) {
    const g = gesture.current
    if (!g || g.id !== e.pointerId) return
    if (e.type === 'pointerup') {
      const point = g.vertical ? e.clientY : e.clientX
      const picked = position(point, g.vertical).picked
      if (!g.dragging) haptic('light')
      change(tabs[picked].id)
    }
    reset()
  }

  return (
    <nav
      className="arc-nav"
      aria-label="Навигация"
      ref={root}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={finish}
      onPointerCancel={finish}
      onLostPointerCapture={finish}
    >
      <div className="nav-track">
        <span className="nav-lens" aria-hidden="true" style={{ '--slot': selected } as React.CSSProperties} />
        {tabs.map(({ id, title, Icon }, i) => (
          <button
            key={id}
            type="button"
            aria-label={title}
            title={title}
            className={i === active ? 'hot' : ''}
            aria-current={id === value ? 'page' : undefined}
            onClick={(e) => {
              if (e.detail === 0) {
                haptic('light')
                change(id)
              }
            }}
          >
            <Icon size={24} weight={i === active ? 'fill' : 'regular'} />
          </button>
        ))}
      </div>
    </nav>
  )
}
