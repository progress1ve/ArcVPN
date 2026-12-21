import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { dateFromServer, subscription } from '../lib/format'
import type { Account, ApiFailure, Billing, Catalog, Devices, Referral, Status } from '../lib/contracts'

type Snapshot = {
  account?: Account
  missingAccount?: boolean
  devices?: Devices
  referral?: Referral
  catalog?: Catalog
  billing?: Billing
  status?: Status
}
export type Session = ReturnType<typeof useSession>
export function useSession() {
  const [data, setData] = useState<Snapshot>({})
  const [phase, setPhase] = useState<'loading' | 'ready' | 'login' | 'error'>('loading')
  const [refreshing, setRefreshing] = useState(false)
  const [extrasLoading, setExtrasLoading] = useState(false)
  const generation = useRef(0)
  const update = useCallback((patch: Snapshot) => setData((prev) => ({ ...prev, ...patch })), [])
  const refresh = useCallback(async () => {
    const current = ++generation.current
    setRefreshing(true)
    try {
      const status = await api.status()
      if (current !== generation.current) return
      if (!Array.isArray(status.keys) || status.keys.some((key) => typeof key?.is_active !== 'boolean')) {
        throw new Error('Invalid subscription status')
      }
      const active = status.keys.some((key) => key.is_active)
      // Do not block opening the cabinet on referral statistics or recurring billing.
      const extras = Promise.allSettled([
        active ? api.referral() : undefined,
        active ? api.billing() : undefined,
      ])
      const [account, devices, catalog] = await Promise.allSettled([
        api.account(),
        active ? api.devices() : undefined,
        api.catalog(),
      ])
      if (current !== generation.current) return
      for (const result of [account, devices, catalog]) {
        if (result.status === 'rejected' && result.reason?.code === 401) throw result.reason
      }
      const next: Snapshot = {
        status,
        missingAccount: account.status === 'rejected' && account.reason?.reason === 'user_not_found',
      }
      if (account.status === 'fulfilled') next.account = account.value
      if (devices.status === 'fulfilled') next.devices = devices.value
      if (catalog.status === 'fulfilled') next.catalog = catalog.value
      setExtrasLoading(true)
      setData(next)
      setPhase('ready')
      void extras.then(([referral, billing]) => {
        if (current !== generation.current) return
        setExtrasLoading(false)
        update({
          referral: referral.status === 'fulfilled' ? referral.value : undefined,
          billing: billing.status === 'fulfilled' ? billing.value : undefined,
        })
      })
    } catch (error) {
      if (current !== generation.current) return
      setPhase((error as ApiFailure).code === 401 ? 'login' : 'error')
      setData({})
    } finally {
      if (current === generation.current) setRefreshing(false)
    }
  }, [update])

  useEffect(() => {
    void refresh()
    return () => {
      generation.current++
    }
  }, [refresh])

  // A free day can end while the Mini App is still open. Only the server can revoke access.
  const expiresAt = data.status?.keys.find((key) => key.is_active)?.expires_at_unix
  useEffect(() => {
    if (!expiresAt) return
    const remaining = expiresAt * 1000 - Date.now()
    if (remaining <= 0 || remaining > 2147482000) return
    const timer = window.setTimeout(() => void refresh(), remaining + 1000)
    return () => clearTimeout(timer)
  }, [expiresAt, refresh])

  const refreshAccount = useCallback(async () => {
    const current = generation.current
    try {
      const account = await api.account()
      if (generation.current === current) update({ account })
    } catch {
      if (generation.current === current) update({ account: undefined })
    }
  }, [update])

  const offer = data.account?.first_purchase_discount_offer
  useEffect(() => {
    if (!offer?.active || offer.claimed_order_id) return
    const expires = offer.expires_at_unix
      ? offer.expires_at_unix * 1000
      : dateFromServer(offer.expires_at_utc || '').getTime()
    const delay = expires - Date.now()
    const timer = delay > 0 && delay < 2147482000 ? setTimeout(refreshAccount, delay + 750) : undefined
    const resume = () => {
      if (!document.hidden) void refreshAccount()
    }
    document.addEventListener('visibilitychange', resume)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', resume)
    }
  }, [offer, refreshAccount])

  return {
    ...data,
    access: subscription(data.status?.keys || []),
    phase,
    refresh,
    refreshing,
    extrasLoading,
    update,
    refreshAccount,
  }
}
