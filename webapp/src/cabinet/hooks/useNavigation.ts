import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { haptic, setNativeBackHandler, tg } from '../../lib/telegram'
import { api } from '../lib/api'
import type { Page, Plan, Tab } from '../lib/contracts'
import { forgetParams, readEntry } from '../lib/intent'

function prepareLaunch(main: HTMLElement) {
  const brand = main.querySelector<HTMLElement>('.arc-brand')
  const mark = brand?.querySelector('img')
  if (!brand || !mark || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  // Measure the destination before animating from the loading position.
  main.dataset.arrival = 'launch'
  const { x, y, width, height } = mark.getBoundingClientRect()
  brand.style.setProperty('--from-x', `calc(50vw - ${x + width / 2}px)`)
  brand.style.setProperty('--from-y', `calc(var(--launch-y) - ${y + height / 2}px)`)
  brand.classList.add('launch-mark')
}

export const isPurchasePage = (page?: Page) => page === 'tariffs' || page === 'custom-tariff'

export type Navigation = ReturnType<typeof useNavigation>
export function useNavigation(purchaseOnly: boolean) {
  const [entry] = useState(() => readEntry())
  const [startPlan, setStartPlan] = useState<Pick<Plan, 'product_code' | 'period_months'>>()
  const [tab, select] = useState<Tab>(purchaseOnly ? 'home' : entry.tab)
  const [stack, setStack] = useState<Page[]>(() =>
    purchaseOnly ? entry.stack.filter(isPurchasePage) : entry.stack,
  )
  const page = stack.at(-1)
  const [offer, setOffer] = useState({
    restricted: entry.isOffer,
    percent: entry.expected,
    winback: entry.winback,
  })
  const localBack = useRef<(() => void) | null>(null)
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

  const switchTab = useCallback(
    (tab: Tab) => {
      select(purchaseOnly ? 'home' : tab)
      setStack([])
    },
    [purchaseOnly],
  )

  const open = useCallback(
    (next: Page, initialPlan?: Plan) => {
      if (purchaseOnly && !isPurchasePage(next)) return
      haptic('light')
      if (next === 'tariffs') {
        setStartPlan(initialPlan)
        setOffer({ restricted: false, percent: 0, winback: false })
      }
      setStack((old) => [...old, next])
    },
    [purchaseOnly],
  )
  const buyOffer = (percent: number) => {
    setStartPlan(undefined)
    setOffer({ restricted: true, percent, winback: false })
    setStack(['tariffs'])
  }
  const back = useCallback(() => {
    const dialog = Array.from(document.querySelectorAll<HTMLDialogElement>('.arc-sheet[open]')).at(-1)
    if (dialog) {
      dialog.dispatchEvent(new Event('cancel', { cancelable: true }))
      return
    }
    if (localBack.current) return localBack.current()
    haptic('light')
    setStack((s) => s.slice(0, -1))
  }, [])

  useLayoutEffect(() => {
    if (!tg?.BackButton) return
    setNativeBackHandler(page || dialogOpen ? back : null)
    return () => setNativeBackHandler(null)
  }, [back, page, dialogOpen])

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
      if (firstRender.current && tg?.initData && main.querySelector('.arc-home, .access-intro')) {
        prepareLaunch(main)
      }
    }
    previousDepth.current = stack.length
    if (!firstRender.current && page) {
      document.querySelector<HTMLElement>('.arc-page h1')?.focus({ preventScroll: true })
    }
    firstRender.current = false
  }, [page, tab, stack.length, purchaseOnly])

  return {
    entry,
    startPlan,
    tab,
    page,
    stack,
    switchTab,
    open,
    offer,
    setOffer,
    buyOffer,
    back,
    localBack,
    setDialogOpen,
  }
}
