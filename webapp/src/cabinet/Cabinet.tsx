import { useCallback, useEffect, useRef, useState } from 'react'
import { haptic, tg } from '../lib/telegram'
import { api } from './lib/api'
import { useSession, type Session } from './hooks/useSession'
import { usePayment } from './hooks/usePayment'
import { isPurchasePage, useNavigation } from './hooks/useNavigation'
import { CabinetContext } from './hooks/useCabinet'
import { Brand, Problem } from './components/Controls'
import { LiquidNav } from './components/LiquidNav'
import { PaymentMethodSheet } from './components/PaymentMethodSheet'
import { PaymentResultSheet } from './components/PaymentResultSheet'
import { HomeScreen } from './screens/HomeScreen'
import { AccessScreen } from './screens/AccessScreen'
import { LoginScreen } from './screens/LoginScreen'
import { ProfileScreen } from './screens/ProfileScreen'
import { AddonsScreen, PurchaseScreen } from './screens/PurchaseScreen'
import { DevicesScreen } from './screens/DevicesScreen'
import { NotificationsScreen, SettingsScreen } from './screens/SettingsScreen'
import { ConnectScreen } from './screens/ConnectScreen'
import { ReferralScreen } from './screens/ReferralScreen'
import { SupportScreen } from './screens/SupportScreen'
import { ChatScreen } from './screens/ChatScreen'

function AccountCabinet({ session }: { session: Session }) {
  const { account, status, refresh } = session
  const purchaseOnly = !session.access.active
  const nav = useNavigation(purchaseOnly)
  const payment = usePayment(status!.telegram_id, refresh)
  const [notice, setNotice] = useState('')
  const [draft, setDraft] = useState('')
  const timer = useRef<number>(undefined)
  const [trialOpen, setTrialOpen] = useState(false)
  const [freeDay, setFreeDay] = useState<'idle' | 'starting' | 'checking' | 'failed'>('idle')
  const activating = freeDay === 'starting'
  const failed = freeDay === 'failed'
  const methods = session.catalog?.payment_methods
  const trialAvailable = (methods?.sbp && account?.trial_methods?.sbp)
    || (methods?.card && account?.trial_methods?.bank_card)
  const canTrial =
    trialAvailable &&
    account?.identity_source === 'email' &&
    account.trial_offer &&
    account.trial_offer.renewal_amount_rub &&
    ['available', 'canceled', 'failed'].includes(account.paid_trial_offer || '')
  const canActivate = purchaseOnly && account?.free_trial_available && !payment.order && freeDay === 'idle'
  const toast = useCallback((message: string) => {
    clearTimeout(timer.current)
    setNotice(message)
    timer.current = window.setTimeout(() => setNotice(''), 2600)
  }, [])
  useEffect(() => () => clearTimeout(timer.current), [])

  async function copy(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      const field = document.createElement('textarea')
      field.value = value
      field.style.cssText = 'position:fixed;opacity:0;top:0;left:0'
      document.body.appendChild(field)
      try {
        field.select()
        if (!document.execCommand('copy')) throw new Error()
      } catch {
        toast('Не удалось скопировать. Проверьте доступ к буферу обмена.')
        return
      } finally {
        field.remove()
      }
    }
    toast(label)
    haptic('success')
  }

  const activate = useCallback(async () => {
    setFreeDay('starting')
    try {
      await api.freeTrial()
      setFreeDay('checking')
      await refresh()
    } catch {
      setFreeDay('failed')
    }
  }, [refresh])

  useEffect(() => {
    if (canActivate) void activate()
  }, [activate, canActivate])

  useEffect(() => {
    if (purchaseOnly) return
    if (freeDay === 'checking') toast('Бесплатный день активирован')
    if (freeDay !== 'idle') setFreeDay('idle')
  }, [purchaseOnly, freeDay, toast])

  const showTrial =
    canTrial && !failed && !activating && !account.free_trial_available && !payment.order
      ? () => setTrialOpen(true)
      : undefined
  const pendingTrial = ['pending', 'created'].includes(account?.paid_trial_offer || '')
  const accessPage =
    purchaseOnly &&
    (!isPurchasePage(nav.page) ||
      canActivate ||
      freeDay !== 'idle' ||
      pendingTrial ||
      payment.state === 'success' ||
      payment.state === 'review')

  function screen() {
    if (accessPage) {
      return (
        <AccessScreen
          activating={activating || Boolean(canActivate)}
          checkingDay={freeDay === 'checking'}
          pendingTrial={pendingTrial}
          retryFree={failed ? activate : undefined}
          showTrial={showTrial}
        />
      )
    }
    switch (nav.page) {
      case 'custom-tariff':
      case 'tariffs':
        return <PurchaseScreen />
      case 'addons':
        return <AddonsScreen />
      case 'devices':
        return <DevicesScreen />
      case 'notifications':
        return tg?.initData ? <NotificationsScreen /> : <ProfileScreen />
      case 'billing':
      case 'email':
      case 'agreement':
        return <SettingsScreen />
      case 'connect':
        return <ConnectScreen />
      case 'chat':
        return <ChatScreen draft={draft} setDraft={setDraft} />
    }
    switch (nav.tab) {
      case 'friends':
        return <ReferralScreen />
      case 'support':
        return <SupportScreen />
      case 'profile':
        return <ProfileScreen />
      default:
        return <HomeScreen showTrial={showTrial} />
    }
  }

  const page = accessPage ? 'access' : nav.page === 'custom-tariff' ? 'tariffs' : (nav.page ?? nav.tab)
  return (
    <CabinetContext.Provider value={{ session, nav, payment, toast, copy }}>
      <main className={'arc-page page-' + page + (nav.page && !accessPage ? ' inner' : '')} key={page}>
        {screen()}
      </main>
      {!purchaseOnly && !nav.page && <LiquidNav value={nav.tab} change={nav.switchTab} />}
      {trialOpen && showTrial && account?.trial_offer && (
        <PaymentMethodSheet
          order={{ kind: 'trial', trial: account.trial_offer }}
          close={() => setTrialOpen(false)}
        />
      )}
      <PaymentResultSheet />
      {notice && (
        <div role="status" className="arc-toast">
          {notice}
        </div>
      )}
    </CabinetContext.Provider>
  )
}

export function Cabinet() {
  const session = useSession()
  return (
    <div className="arc" lang="ru">
      {session.phase === 'loading' && (
        <main className="arc-page arc-center" aria-label="Загружаем кабинет" aria-busy="true">
          <Brand />
        </main>
      )}
      {session.phase === 'error' && (
        <main className="arc-page arc-center">
          <Brand />
          <Problem retry={session.refresh}>Кабинет временно недоступен. Проверьте подключение.</Problem>
        </main>
      )}
      {session.phase === 'login' && <LoginScreen done={session.refresh} />}
      {session.phase === 'ready' && session.status && (
        <AccountCabinet key={session.status.telegram_id} session={session} />
      )}
    </div>
  )
}
