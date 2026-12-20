import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { haptic, setNativeBackHandler, tg } from '../../lib/telegram'
import { api } from '../lib/api'
import type { Page, Tab } from '../lib/contracts'
import { forgetParams, readEntry } from '../lib/intent'

export type Navigation = ReturnType<typeof useNavigation>
export function useNavigation() {
  const [entry] = useState(() => readEntry())
  const [tab, select] = useState<Tab>(entry.tab)
  const [stack, setStack] = useState<Page[]>(entry.stack)
  const page = stack.at(-1)
  const [offer, setOffer] = useState({
    restricted: entry.isOffer,
    percent: entry.expected,
    winback: entry.winback,
  })
  const [localBack, setLocalBack] = useState<(() => void) | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const firstRender = useRef(true)
  const previousDepth = useRef(stack.length)

  useEffect(() => {
    if (!entry.isOffer) return
    if (entry.from === 'trial_pre_expiry_tg' || entry.from === 'first_purchase_discount_10') {
      void api.track('clicked', 'telegram')
    }
    forgetParams('offer_entry')
  }, [entry])

  const switchTab = useCallback((tab: Tab) => {
    select(tab)
    setStack([])
  }, [])

  const open = useCallback((next: Page) => {
    haptic('light')
    if (next === 'tariffs') setOffer({ restricted: false, percent: 0, winback: false })
    setStack((old) => [...old, next])
  }, [])
  const buyOffer = (percent: number) => {
    setOffer({ restricted: true, percent, winback: false })
    setStack(['tariffs'])
  }
  const back = useCallback(() => {
    const dialog = Array.from(document.querySelectorAll<HTMLDialogElement>('.arc-sheet[open]')).at(-1)
    if (dialog) {
      dialog.dispatchEvent(new Event('cancel', { cancelable: true }))
      return
    }
    if (localBack) return localBack()
    haptic('light')
    setStack((s) => s.slice(0, -1))
  }, [localBack])

  useEffect(() => {
    if (!tg?.BackButton) return
    setNativeBackHandler(page || dialogOpen || localBack ? back : null)
    return () => setNativeBackHandler(null)
  }, [back, page, dialogOpen, localBack])

  useLayoutEffect(() => {
    window.scrollTo(0, 0)
    const main = document.querySelector<HTMLElement>('.arc-page')
    if (main) {
      main.dataset.arrival = firstRender.current
        ? 'initial'
        : stack.length < previousDepth.current
          ? 'back'
          : stack.length > previousDepth.current
            ? 'next'
            : 'tab'
    }
    previousDepth.current = stack.length
    if (!firstRender.current && page) {
      document.querySelector<HTMLElement>('.arc-page h1')?.focus({ preventScroll: true })
    }
    firstRender.current = false
  }, [page, tab, stack.length])

  return {
    entry,
    tab,
    page,
    stack,
    switchTab,
    open,
    offer,
    setOffer,
    buyOffer,
    back,
    setLocalBack,
    setDialogOpen,
  }
}
