<script>
  import { onDestroy, onMount, tick } from 'svelte'
  import { fade, fly, slide } from 'svelte/transition'
  import { cubicOut } from 'svelte/easing'
  import QRCode from 'qrcode'
  import { fetchDeviceLinks, restoreDevice } from '../lib/api.js'
  import { status, tariffs, referral, loadStatus, loadTariffs, loadReferral } from '../lib/data.js'
  import { tg, getUser, haptic, selectionHaptic, openExternal, openTelegram, openPayment, setNativeBackHandler } from '../lib/telegram.js'
  import { copyText, toastMsg, toast } from '../lib/ui.js'
  import { fetchAccount, fetchPublicConfig, fetchPreferences, fetchDevices, renameDevice, releaseDevice, fetchSupportMessages, sendSupportMessage, requestSupportManager, savePreferences, requestEmailCode, verifyEmailCode, unlinkEmail, createSbpPayment, createCardPayment, createAddonPayment, createEmailTrialPayment, startEmailFreeTrial, validatePromocode, fetchSbpPayment, fetchRecurringPayment, disableRecurringPayment, logout, trackTrialPreExpiryEvent } from '../lib/api.js'
  import { daysLeft, daysWord, formatBytes, formatDate } from '../lib/format.js'
  import ArcIcon from '../components/ArcIcon.svelte'
  import DeviceIcon from '../components/DeviceIcon.svelte'
  import IncyIcon from '../components/IncyIcon.svelte'

  loadStatus()
  loadTariffs()
  loadReferral()

  const asset = `${import.meta.env.BASE_URL}assets/arc-flow`
  const user = getUser()
  const isTelegramWebApp = Boolean(tg?.initData)
  const tabs = [
    { id: 'home', icon: 'home', label: 'Главная' },
    { id: 'friends', icon: 'gift', label: 'Друзья' },
    { id: 'support', icon: 'headset', label: 'Поддержка' },
    { id: 'settings', icon: 'settings', label: 'Настройки' },
  ]
  const faqs = [
    ['VPN не подключается', 'Обновите подписку в Happ, включите «Автовыбор» и повторите подключение. Если не помогло — пришлите в чат модель устройства и скриншот ошибки.'],
    ['Как подключить новое устройство?', 'На главной нажмите «Подключить VPN», выберите устройство, установите Happ и импортируйте подписку. Один слот занимает одно добавленное устройство.'],
    ['Не открывается нужный сайт или приложение', 'Переключитесь на профиль «с обходом глушилок» и перезапустите приложение. Напишите нам название сервиса, если он всё ещё недоступен.'],
    ['Как управлять автопродлением?', 'Откройте Настройки → Оплата и автопродление. Там можно проверить сохранённый способ оплаты и отключить следующее списание.'],
  ]
  const supportTopics = [
    { title: 'VPN не подключается', hint: 'Помощь с подключением', draft: 'Здравствуйте! VPN не подключается, пользоваться им не получается. Пожалуйста, помогите восстановить подключение.' },
    { title: 'Не открывается сайт или приложение', hint: 'Проблема с доступом', draft: 'Здравствуйте! При включённом VPN не открывается нужный сайт или приложение. Помогите разобраться и подобрать рабочий профиль.' },
    { title: 'Оплата и подписка', hint: 'Подписка не активировалась', draft: 'Здравствуйте! После оплаты подписка не активировалась. Пожалуйста, проверьте платёж и помогите восстановить доступ.' },
    { title: 'VPN постоянно отключается', hint: 'Нестабильное соединение', draft: 'Здравствуйте! VPN постоянно отключается, соединение нестабильное. Пожалуйста, помогите найти причину и настроить стабильное подключение.' },
    { title: 'Низкая скорость', hint: 'Медленно загружаются страницы', draft: 'Здравствуйте! С VPN очень низкая скорость: страницы и приложения загружаются медленно. Пожалуйста, помогите проверить соединение и подобрать подходящую локацию.' },
  ]
  const appCatalog = {
    happ: {
      label: 'Happ',
      art: `${asset}/connect-happ-phone-v2.png`,
      stores: {
        iphone: 'https://apps.apple.com/ru/app/happ-proxy-utility/id6783623643',
        android: 'https://play.google.com/store/apps/details?id=com.happproxy',
        windows: 'https://github.com/Happ-proxy/happ-desktop/releases/latest/download/setup-Happ.x64.exe',
        linux: 'https://happ.info/',
      },
    },
    incy: {
      label: 'INCY',
      art: `${asset}/connect-incy-phone-v1.png`,
      stores: {
        iphone: 'https://apps.apple.com/ru/app/incy/id6756943388',
        android: 'https://play.google.com/store/apps/details?id=llc.itdev.incy',
        windows: 'https://github.com/INCY-DEV/incy-platforms/releases/latest/download/incy-windows-setup.exe',
        linux: 'https://incy.host/download/linux',
      },
    },
  }
  const devicesList = [
    { id: 'iphone', label: 'iPhone / iPad', hint: 'App Store', icon: 'apple' },
    { id: 'android', label: 'Android', hint: 'Google Play', icon: 'android' },
    { id: 'windows', label: 'Windows', hint: 'PC', icon: 'windows' },
    { id: 'linux', label: 'Linux', hint: 'Desktop', icon: 'linux' },
  ]

  let active = 'home'
  let openFaq = -1
  let referralLinkType = 'site'
  let connectOpen = false
  let connectStage = 'device'
  let selectedDevice = 'iphone'
  let selectedConnectApp = 'happ'
  let settingsPage = 'main'
  let settingsReturnTab = 'settings'
  let account = null
  let preferences = { expiry: true, traffic: true, connection: true }
  let registeredDevices = []
  let restorableDevices = []
  let restoreNotice = ''
  let deviceOnlineTotal = 0
  let deviceLimit = 2
  let editingDeviceId = null
  let deviceNameDraft = ''
  let releaseConfirmId = null
  let deviceActionBusy = false
  let linkDevice = null
  $: if (active !== 'settings' || settingsPage !== 'devices') linkDevice = null
  let accountLoading = true
  let settingsError = ''
  let emailInput = ''
  let emailCode = ''
  let emailStep = 'email'
  let emailBusy = false
  let emailMessage = ''
  let emailAuthMode = 'login'
  let referralQrOpen = false
  let referralQrData = ''
  let paidTrialMethod = 'sbp'
  let freeTrialBusy = false
  let freeTrialAttempted = false
  let freeTrialMessage = ''
  let paidTrialBusy = false
  let paidTrialMessage = ''
  let paidTrialDismissed = false
  let logoutConfirmOpen = false
  let logoutBusy = false
  let botLoginUrl = ''
  let supportChatOpen = false
  let supportMessages = []
  let supportInput = ''
  let supportTopicOpen = false
  let supportTopicTrigger
  let supportTopicPlacement = { left:16, bottom:120, maxHeight:500, width:328 }
  let supportComposer
  function composerSize(node) {
    const resize = () => {
      node.style.height = '0px'
      const limit = Math.min(220, Math.max(96, window.innerHeight * .28))
      const height = node.scrollHeight
      node.style.height = `${Math.min(height, limit)}px`
      node.style.overflowY = height > limit ? 'auto' : 'hidden'
    }
    resize()
    window.addEventListener('resize', resize)
    return { update: resize, destroy: () => window.removeEventListener('resize', resize) }
  }
  let supportBusy = false
  let supportError = ''
  let supportSendFailed = false
  let supportPoll = null
  let supportHistory
  let supportLoading = false
  let supportAiEnabled = false
  let supportAiPending = false
  let supportAiHandoff = false
  let supportManagerMessageId = null
  let supportManagerRequested = false
  let supportManagerBusy = false
  let supportManagerRevision = 0
  let supportManagerError = ''
  let supportFetchBusy = false
  let supportLastPoll = 0
  let reducedMotion = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  let motionPreference
  const syncMotion = (event) => reducedMotion = event.matches
  function positionSupportTopics() {
    if (!supportTopicTrigger) return
    const trigger = supportTopicTrigger.getBoundingClientRect()
    const screen = supportTopicTrigger.closest('.screen')
    const bounds = screen.getBoundingClientRect()
    const style = getComputedStyle(screen)
    const left = bounds.left + parseFloat(style.paddingLeft)
    const right = bounds.right - parseFloat(style.paddingRight)
    const width = Math.min(428, right - left)
    supportTopicPlacement = { left:Math.min(Math.max(left,trigger.left),right-width), bottom:innerHeight-trigger.top+12, maxHeight:Math.max(0,trigger.top-parseFloat(style.paddingTop)-12), width }
  }
  function openSupportTopics() {
    positionSupportTopics()
    supportTopicOpen = true
  }
  function topicExpand(node, { duration = 280 }) {
    const from = supportTopicTrigger.getBoundingClientRect()
    const to = node.getBoundingClientRect()
    const dx = from.left + from.width / 2 - to.left - to.width / 2
    const dy = from.top + from.height / 2 - to.top - to.height / 2
    const sx = from.width / to.width, sy = from.height / to.height
    return { duration, easing:cubicOut, css:(t,u) => `transform-origin:50% 50%;transform:translate(${dx*u}px,${dy*u}px) scale(${sx+(1-sx)*t},${sy+(1-sy)*t});opacity:${t};` }
  }
  function dialogFocus(node, close) {
    const previous = document.activeElement
    const scrollStyle = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const controls = () => [...node.querySelectorAll('button:not(:disabled),a[href],input:not(:disabled),textarea:not(:disabled),[tabindex="0"]')].filter(element => element.getClientRects().length)
    tick().then(() => controls()[0]?.focus({ preventScroll:true }))
    const handleKey = (event) => {
      if (event.key === 'Escape') { event.preventDefault(); previous?.focus({preventScroll:true}); close(); return }
      if (event.key !== 'Tab') return
      const items = controls()
      const first = items[0], last = items.at(-1)
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
    }
    node.addEventListener('keydown', handleKey)
    return { destroy() { node.removeEventListener('keydown',handleKey); document.body.style.overflow=scrollStyle; if (previous?.isConnected && (node.contains(document.activeElement) || document.activeElement === document.body)) previous.focus({preventScroll:true}) } }
  }
  $: screenKey = addonsOpen ? 'addons' : purchaseOpen ? `purchase-${purchaseCustom}` : connectOpen ? `connect-${connectStage}` : `${active}-${settingsPage}-${supportChatOpen}`
  let purchaseOpen = false
  let addonsOpen = false
  let addonBusy = ''
  let addonLteGb = 0
  let addonDevices = 0
  let purchaseCustom = false
  let customDevices = 3
  let customLteGb = 45
  let customMonths = 3
  let planStrip
  let selectedPlanId = null
  let selectedProduct = 'standard'
  let requestedPlanMonths = 0
  let purchaseDevices = 2
  let purchaseLteGb = 20
  let paymentBusy = false
  let paymentChecking = false
  let paymentOrderId = ''
  let paymentConfirmationUrl = ''
  let paymentState = 'idle'
  let paymentKind = 'subscription'
  let paymentMessage = ''
  let paymentPoll = null
  let paymentMethodOpen = false
  let selectedPaymentMethod = 'sbp'
  let autoRenew = true
  let promoCode = ''
  let promoQuote = null
  let promoBusy = false
  let promoMessage = ''
  let offerAutoApply = false
  let preExpiryShownTracked = false
  let preExpiryFlowActive = false
  let offerFlowExpectsDiscount = false
  let offerFlowExpectedPercent = 0
  let offerFlowExpectedAmountCents = 0
  let discountRefreshTimer
  let confirmedCheckoutPrice = null
  let preExpiryUnavailableMessage = ''
  let recurring = { enabled: false, method: null, provider_ready: false }
  let recurringBusy = false
  let recurringConfirm = false

  Promise.allSettled([fetchAccount(), fetchPreferences(), fetchDevices(), fetchRecurringPayment()]).then(([accountResult, preferenceResult, deviceResult, recurringResult]) => {
    if (accountResult.status === 'fulfilled') account = accountResult.value
    if (preferenceResult.status === 'fulfilled') preferences = preferenceResult.value.notifications
    if (deviceResult.status === 'fulfilled') {
      registeredDevices = deviceResult.value.devices || []
      restorableDevices = deviceResult.value.restorable || []
      deviceOnlineTotal = Number(deviceResult.value.online_total || 0)
      deviceLimit = Math.max(1, Number(deviceResult.value.device_limit || 2))
    }
    if (recurringResult.status === 'fulfilled') recurring = recurringResult.value
    accountLoading = false
  })
  fetchPublicConfig().then((value) => { botLoginUrl = value.bot_url || '' }).catch(() => {})

  $: keys = $status.data?.keys ?? []
  $: activeKeys = keys.filter((key) => key.is_active)
  $: primary = activeKeys[0] ?? keys[0] ?? null
  $: links = $status.data?.links ?? {}
  $: plans = $tariffs.data?.tariffs ?? []
  $: productPlans = plans.filter((plan) => (plan.product_code || 'standard') === selectedProduct)
  $: preferredPlan = productPlans.find((plan) => Number(plan.period_months) === 3) || productPlans[0] || plans[0]
  $: requestedPlan = requestedPlanMonths
    ? productPlans.find((plan) => Number(plan.period_months) === requestedPlanMonths)
    : null
  $: if (requestedPlan?.id && selectedPlanId !== requestedPlan.id) selectedPlanId = requestedPlan.id
  $: if (!selectedPlanId && plans.length) selectedPlanId = preferredPlan?.id || plans[0].id
  $: selectedPlan = plans.find((plan) => plan.id === selectedPlanId) || preferredPlan || null
  $: customPlan = plans.find((plan) => plan.product_code === 'standard' && Number(plan.period_months) === customMonths)
    || plans.find((plan) => Number(plan.period_months) === customMonths) || null
  $: if (purchaseCustom && customPlan && selectedPlanId !== customPlan.id) selectedPlanId = customPlan.id
  $: customBaseRub = customTariffPrice(plans, customMonths, customDevices, customLteGb)
  $: customMonthlyReferenceRub = customTariffPrice(plans, 1, customDevices, customLteGb)
  $: customComparisonRub = customMonths > 1 ? customMonthlyReferenceRub * customMonths : 0
  $: customSavingsRub = Math.max(0, customComparisonRub - customBaseRub)
  $: purchaseMonths = purchaseCustom ? customMonths : Math.max(1, Number(selectedPlan?.period_months) || Math.round(Number(selectedPlan?.duration_days || 30) / 30))
  $: purchaseBaseRub = purchaseCustom ? customBaseRub : Number(selectedPlan?.price_rub || 0)
  $: purchaseDevices = purchaseCustom ? customDevices : Number(selectedPlan?.device_limit || 2)
  $: purchaseLteGb = purchaseCustom ? customLteGb : Number(selectedPlan?.lte_quota_gb || 0)
  $: purchaseQuoteKey = `${selectedPlan?.id || 0}:${purchaseCustom ? `${purchaseDevices}:${purchaseLteGb}` : 'fixed'}`
  $: preExpiryOffer = account?.trial_pre_expiry_offer?.eligible ? account.trial_pre_expiry_offer : null
  $: discountPilotOffer = account?.first_purchase_discount_offer?.active ? account.first_purchase_discount_offer : null
  $: hasFirstPurchaseDiscount = Boolean(discountPilotOffer?.has_discount)
  $: earlyDiscount = hasFirstPurchaseDiscount && Boolean(discountPilotOffer?.early_schedule)
  $: scheduleDiscountRefresh(earlyDiscount ? discountPilotOffer?.expires_at_utc : null, Boolean(discountPilotOffer?.claimed_order_id))
  $: serverStandardMonthlyPlan = plans.find((plan) => (plan.product_code || 'standard') === 'standard' && Number(plan.period_months) === 1) || null
  $: preExpiryPriceRub = Number(serverStandardMonthlyPlan?.price_rub || preExpiryOffer?.price_rub || 0)
  $: legacyDiscountBaseCents = Math.round(Number(serverStandardMonthlyPlan?.price_rub || 0) * 100) || Number(discountPilotOffer?.base_amount_cents || 0)
  $: legacyDiscountFinalCents = discountedSubscriptionCents(legacyDiscountBaseCents, discountPilotOffer?.discount_percent)
  $: discountBaseCents = earlyDiscount ? Math.round(purchaseBaseRub * 100) : legacyDiscountBaseCents
  $: discountFinalCents = discountedSubscriptionCents(discountBaseCents, discountPilotOffer?.discount_percent)
  $: quotedDiscountCents = earlyDiscount && discountPilotOffer?.claimed_order_id
    && Number(discountPilotOffer.claimed_tariff_id) === Number(selectedPlan?.id)
    ? Number(discountPilotOffer.final_amount_cents)
    : discountFinalCents
  $: preExpiryButtonText = preExpiryPriceRub > 0
    ? `Продлить на месяц за ${preExpiryPriceRub} ₽`
    : (preExpiryOffer?.button_text || '')
  $: preExpirySubtext = preExpiryOffer?.subtext || 'Оставшиеся дни триала сохранятся. Подписка добавит 30 дней к текущему сроку'
  $: homeOfferActive = Boolean(preExpiryOffer || discountPilotOffer)
  $: homeOfferButtonText = earlyDiscount ? `Выбрать тариф со скидкой ${discountPilotOffer.discount_percent}%`
    : hasFirstPurchaseDiscount && legacyDiscountFinalCents > 0
    ? `Продлить на месяц за ${rubFromCents(legacyDiscountFinalCents)}`
    : (preExpiryButtonText || (discountPilotOffer && discountBaseCents > 0 ? `Продлить на месяц за ${rubFromCents(discountBaseCents)}` : discountPilotOffer?.button_text || ''))
  $: homeOfferSubtext = discountPilotOffer?.subtext || preExpirySubtext
  $: discountAppliesToSelection = hasFirstPurchaseDiscount && Boolean(selectedPlan)
    && (earlyDiscount
      ? (!discountPilotOffer.claimed_order_id || Number(discountPilotOffer.claimed_tariff_id) === Number(selectedPlan.id))
      : (!purchaseCustom && Number(selectedPlan.id) === Number(discountPilotOffer?.tariff_id)))
    && !(promoQuote && promoQuote.quote_key === purchaseQuoteKey)
  $: preExpiryOrderActive = Boolean(paymentOrderId) || paymentState !== 'idle'
  $: legacyOfferFlow = preExpiryFlowActive && !earlyDiscount
  $: preExpiryLoading = legacyOfferFlow && !preExpiryOrderActive && (accountLoading || $tariffs.loading)
  $: discountOfferMatchesExpectation = hasFirstPurchaseDiscount
    && (!offerFlowExpectedPercent || Number(discountPilotOffer?.discount_percent || 0) === offerFlowExpectedPercent)
    && (!offerFlowExpectedAmountCents || legacyDiscountFinalCents === offerFlowExpectedAmountCents)
  $: activeOfferTarget = offerFlowExpectsDiscount
    ? (discountOfferMatchesExpectation ? discountPilotOffer : null)
    : (discountPilotOffer || preExpiryOffer)
  $: preExpiryConfirmed = legacyOfferFlow
    && !preExpiryLoading
    && Boolean(activeOfferTarget)
    && Boolean(serverStandardMonthlyPlan)
    && Number(serverStandardMonthlyPlan.id) === Number(activeOfferTarget.tariff_id)
  $: preExpiryBlocked = legacyOfferFlow && !preExpiryOrderActive && !preExpiryLoading && !preExpiryConfirmed
  $: if (preExpiryConfirmed) {
    if (selectedProduct !== 'standard') selectedProduct = 'standard'
    if (requestedPlanMonths !== 1) requestedPlanMonths = 1
    if (purchaseCustom) purchaseCustom = false
    if (selectedPlanId !== serverStandardMonthlyPlan.id) selectedPlanId = serverStandardMonthlyPlan.id
  }
  $: if (active === 'home' && !purchaseOpen && preExpiryOffer && !preExpiryShownTracked) {
    preExpiryShownTracked = true
    trackTrialPreExpiryEvent('shown', 'webapp')
  }
  $: if (offerAutoApply && !accountLoading && selectedPlan && Number(selectedPlan.period_months) === 3) {
    offerAutoApply = false
    queueMicrotask(() => applyPromocode())
  }
  $: purchaseTotalRub = promoQuote && promoQuote.quote_key === purchaseQuoteKey
    ? Number(promoQuote.final_amount_rub)
    : purchaseBaseRub
  $: purchaseTotalCents = promoQuote && promoQuote.quote_key === purchaseQuoteKey
    ? Math.round(Number(promoQuote.final_amount_rub) * 100)
    : discountAppliesToSelection
      ? quotedDiscountCents
      : Math.round(purchaseBaseRub * 100)
  $: purchaseMonthlyRub = Math.round(purchaseTotalRub / purchaseMonths)
  $: addonTotalRub = ({5:20,15:35,30:60,45:90,75:175,115:290}[addonLteGb] || 0) + addonDevices * 25
  $: addonDeviceMax = Math.max(0, 15 - deviceLimit)
  const supportGuideLinks = new Map([
    ['https://www.happ.su/main/dev-docs/routing', 'Happ · маршрутизация'],
    ['https://www.happ.su/main', 'Happ · версии приложения'],
    ['https://docs.incy.cc/routing/', 'INCY · маршрутизация'],
    ['https://docs.incy.cc/deep-links/', 'INCY · импорт подписки'],
  ])

  $: supportTimeline = supportMessages.map((message, index) => {
    const day = chatDayKey(message.created_at)
    const source = message.is_ai && message.body.match(/\n\n[^\n]+ — (https:\/\/\S+)$/)
    const guideUrl = source && supportGuideLinks.has(source[1]) ? source[1] : null
    const body = guideUrl ? message.body.slice(0, source.index) : message.body
    return { ...message, body, guideUrl, showDay: index === 0 || day !== chatDayKey(supportMessages[index - 1]?.created_at), dayLabel: chatDayLabel(message.created_at) }
  })
  $: remainingDays = primary?.is_active ? daysLeft(primary.expires_at_unix) : 0
  $: onlineDevices = activeKeys.reduce((total, key) => total + Number(key.online_devices || 0), 0)
  $: trafficValue = 'Безлимит'
  $: lteQuotaBytes = Number(primary?.lte_quota_gb || account?.lte_quota_gb || 0) * 1024 ** 3
  $: lteUsedBytes = Number(primary?.lte_used_bytes || account?.lte_used_bytes || 0)
  $: lteValue = lteQuotaBytes ? formatBytes(Math.max(0, lteQuotaBytes - lteUsedBytes)) : '—'
  $: ref = $referral.data ?? {}
  $: referralBonus = Number(ref.purchase_bonus_days ?? 15)
  $: referralEntryBonus = Number(ref.trial_bonus_days ?? 5)
  $: referralSiteLink = ref.site_link || (ref.code ? `${location.origin}/invite/${encodeURIComponent(ref.code)}` : '')
  $: referralTelegramLink = ref.telegram_link || ref.link || ''
  $: currentReferralLink = referralLinkType === 'site' ? referralSiteLink : referralTelegramLink
  $: subKey = activeKeys.find((key) => key.has_sub) || keys.find((key) => key.has_sub) || null
  $: currentDevice = devicesList.find((item) => item.id === selectedDevice) || devicesList[0]
  $: currentConnectApp = appCatalog[selectedConnectApp] || appCatalog.happ
  $: displayName = user ? [user.first_name, user.last_name].filter(Boolean).join(' ') || 'Пользователь' : 'Пользователь ArcVPN'
  $: username = user?.username ? `@${user.username}` : 'Telegram подключён'
  $: telegramId = $status.data?.telegram_id || user?.id || null
  $: {
    purchaseOpen
    supportChatOpen
    settingsPage
    connectOpen
    addonsOpen
    setNativeBackHandler(
      purchaseOpen || addonsOpen || supportChatOpen || settingsPage !== 'main' || connectOpen || paymentMethodOpen
        ? handleNativeBack
        : null,
    )
  }

  function handleNativeBack() {
    haptic('light')
    if (supportTopicOpen) { supportTopicOpen = false; return }
    if (paymentMethodOpen) { paymentMethodOpen = false; return }
    if (addonsOpen) { addonsOpen = false; return }
    if (connectOpen) {
      if (connectStage === 'guide') { connectStage = 'app'; return }
      if (connectStage === 'app') { connectStage = 'device'; return }
      return closeConnect()
    }
    if (purchaseOpen) {
      if (purchaseCustom) return closeCustomTariff()
      return closePurchase()
    }
    if (supportChatOpen) return closeSupportChat()
    if (settingsPage !== 'main') {
      settingsPage = 'main'
      active = settingsReturnTab
    }
  }

  function slidingNavigation(node) {
    let frame = 0
    let readyFrame = 0
    let destroyed = false
    const buttons = [...node.querySelectorAll('button')]
    function measure() {
      if (destroyed) return
      const button = node.querySelector('button.active')
      if (!button) return
      const bounds = button.getBoundingClientRect()
      const container = node.getBoundingClientRect()
      node.style.setProperty('--selection-x', `${bounds.left - container.left - node.clientLeft}px`)
      node.style.setProperty('--selection-y', `${bounds.top - container.top - node.clientTop}px`)
      node.style.setProperty('--selection-width', `${bounds.width}px`)
      node.style.setProperty('--selection-height', `${bounds.height}px`)
      if (!node.classList.contains('selection-ready') && !readyFrame) {
        readyFrame = requestAnimationFrame(() => {
          readyFrame = 0
          if (!destroyed) node.classList.add('selection-ready')
        })
      }
    }
    function schedule() {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(measure)
    }
    const observer = new ResizeObserver(schedule)
    observer.observe(node)
    buttons.forEach(button => observer.observe(button))
    schedule()
    return {
      update() { tick().then(() => { if (!destroyed) schedule() }) },
      destroy() {
        destroyed = true
        observer.disconnect()
        cancelAnimationFrame(frame)
        cancelAnimationFrame(readyFrame)
      },
    }
  }

  function selectTab(id) {
    if (id === active) return
    selectionHaptic()
    active = id
    if (id !== 'support') closeSupportChat()
    if (id !== 'settings') settingsPage = 'main'
    openFaq = -1
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  function openSettingsPage(page) {
    haptic('light')
    settingsError = ''
    settingsReturnTab = active
    active = 'settings'
    settingsPage = page
    if (page === 'devices') refreshDevices()
    if (page === 'billing') refreshRecurring()
  }

  async function refreshRecurring() {
    try { recurring = await fetchRecurringPayment() }
    catch (_) { settingsError = 'Не удалось загрузить настройки автопродления' }
  }

  async function removeRecurring() {
    if (!recurringConfirm) { recurringConfirm = true; return }
    recurringBusy = true
    try {
      await disableRecurringPayment()
      recurring = { ...recurring, enabled: false, method: null }
      recurringConfirm = false
      settingsError = ''
    } catch (_) { settingsError = 'Не удалось отключить автопродление. Попробуйте ещё раз.' }
    finally { recurringBusy = false }
  }

  async function refreshDevices() {
    try {
      const result = await fetchDevices()
      registeredDevices = result.devices || []
      restorableDevices = result.restorable || []
      deviceOnlineTotal = Number(result.online_total || 0)
      deviceLimit = Math.max(1, Number(result.device_limit || 2))
    } catch (_) {
      settingsError = 'Не удалось обновить список устройств'
    }
  }

  function openDevices() {
    openSettingsPage('devices')
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function togglePreference(key) {
    const previous = preferences
    preferences = { ...preferences, [key]: !preferences[key] }
    haptic('light')
    try {
      const result = await savePreferences({ [key]: preferences[key] })
      preferences = result.notifications
    } catch (_) {
      preferences = previous
      settingsError = 'Не удалось сохранить настройку'
    }
  }

  async function sendEmailCode(purpose = 'link') {
    emailBusy = true
    emailMessage = ''
    try {
      await requestEmailCode(emailInput.trim(), purpose)
      emailStep = 'code'
      localStorage.setItem('arcvpn-email-flow', JSON.stringify({ email: emailInput.trim(), purpose, requestedAt: Date.now() }))
      emailMessage = import.meta.env.DEV ? 'Тестовый код: 123456' : 'Код отправлен. Проверьте почту.'
    } catch (error) {
      emailMessage = error.reason === 'email_unavailable' ? 'Отправка писем ещё не настроена на сервере.' : 'Не удалось отправить код. Проверьте email.'
    } finally { emailBusy = false }
  }

  async function confirmEmailCode(purpose = 'link') {
    emailBusy = true
    emailMessage = ''
    try {
      const result = await verifyEmailCode(emailInput.trim(), emailCode.trim(), purpose)
      if (purpose === 'login' || purpose === 'register' || purpose === 'auto') {
        await Promise.all([loadStatus({ force: true }), loadTariffs({ force: true }), loadReferral({ force: true })])
        account = await fetchAccount()
        emailStep = 'email'
        emailCode = ''
        emailMessage = ''
      } else {
        account = { ...(account || {}), email: result.email, email_verified: true }
        emailMessage = 'Email подтверждён и теперь подходит для входа.'
      }
      localStorage.removeItem('arcvpn-email-flow')
    } catch (error) {
      emailMessage = error.reason === 'email_in_use' ? 'Этот email уже привязан к другому аккаунту.' : 'Неверный или просроченный код.'
    } finally { emailBusy = false }
  }

  async function removeEmail() {
    emailBusy = true
    try {
      await unlinkEmail()
      account = { ...(account || {}), email: null, email_verified: false }
      emailInput = ''
      emailCode = ''
      emailStep = 'email'
      localStorage.removeItem('arcvpn-email-flow')
      emailMessage = 'Email отвязан.'
    } catch (_) { emailMessage = 'Не удалось отвязать email.' }
    finally { emailBusy = false }
  }

  function deviceIcon(platform) {
    if (platform === 'ios' || platform === 'macos') return 'apple'
    if (platform === 'android') return 'android'
    if (platform === 'windows') return 'windows'
    return 'unknown'
  }

  function shareReferral() {
    if (!currentReferralLink) return
    const text = referralBonus > 0
      ? `После первой оплаты в ArcVPN получим по ${referralBonus} ${daysWord(referralBonus)}.`
      : 'Приглашение в ArcVPN'
    openTelegram(`https://t.me/share/url?url=${encodeURIComponent(currentReferralLink)}&text=${encodeURIComponent(text)}`)
  }

  async function openReferralQr() {
    if (!currentReferralLink) return
    haptic('light')
    referralQrData = await QRCode.toDataURL(currentReferralLink, {
      width: 720, margin: 2, errorCorrectionLevel: 'H',
      color: { dark: '#07111f', light: '#ffffff' },
    })
    referralQrOpen = true
  }

  async function buyPaidTrial() {
    if (paidTrialBusy || !account?.trial_offer?.renewal_amount_rub) return
    paidTrialBusy = true
    paidTrialMessage = ''
    if (paymentState === 'canceled') resetPayment()
    try {
      const result = await createEmailTrialPayment(paidTrialMethod, account.trial_offer.renewal_amount_rub)
      paymentKind = 'trial'
      paymentMessage = 'Завершите оплату в приложении банка. Здесь появится подтверждение.'
      paymentOrderId = result.order_id
      paymentConfirmationUrl = result.confirmation_url
      paymentState = 'awaiting'
      savePendingPayment()
      openPayment(result.confirmation_url)
      startPaymentPolling(true)
    } catch (error) {
      paidTrialMessage = ({
        recurring_method_not_enabled: 'Автопродление для этого способа оплаты пока недоступно.',
        trial_terms_changed: 'Цена Стандарта изменилась. Проверьте обновлённые условия и повторите оплату.',
        paid_trial_already_used: 'Пробный период уже был использован.',
        payment_provider_unavailable: 'Банк сейчас недоступен. Попробуйте позже — повторно оплачивать ничего не нужно.',
        paid_trial_payment_pending: 'Платёж уже создан. Завершите его или дождитесь отмены банком.',
      })[error.reason] || 'Не удалось создать платёж. Попробуйте ещё раз.'
      if (error.reason === 'trial_terms_changed') await refreshTrialAccount()
    } finally { paidTrialBusy = false }
  }

  $: if (account?.free_trial_available && !accountLoading && !freeTrialAttempted && (!paymentOrderId || paymentState === 'canceled')) activateFreeTrial()

  async function activateFreeTrial() {
    if (freeTrialBusy) return
    freeTrialBusy = true
    freeTrialAttempted = true
    freeTrialMessage = ''
    try {
      await startEmailFreeTrial()
      paidTrialDismissed = true
      await Promise.all([loadStatus({force:true}), refreshDevices(), refreshTrialAccount()])
      toast('Бесплатный день активирован')
    } catch (_) {
      freeTrialMessage = 'Не удалось активировать бесплатный день. Попробуйте ещё раз или напишите в поддержку.'
    } finally { freeTrialBusy = false }
  }

  function dismissPaidTrial() {
    paidTrialDismissed = true
    localStorage.setItem('arcvpn-paid-trial-dismissed', '1')
  }

  function reopenPaidTrial() {
    paidTrialDismissed = false
    localStorage.removeItem('arcvpn-paid-trial-dismissed')
  }

  async function confirmLogout() {
    if (logoutBusy) return
    logoutBusy = true
    try {
      await logout()
      localStorage.removeItem('arcvpn-pending-payment')
      window.location.assign('/app')
    } catch (_) {
      logoutBusy = false
    }
  }

  function chatTime(value) {
    if (!value) return ''
    const date = chatDate(value)
    return Number.isNaN(date.getTime()) ? String(value).slice(11, 16) : new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' }).format(date)
  }

  function chatDate(value) {
    const normalized = String(value || '').includes('T') ? String(value || '') : `${String(value || '').replace(' ', 'T')}Z`
    return new Date(normalized)
  }

  function chatDayKey(value) {
    const date = chatDate(value)
    return Number.isNaN(date.getTime()) ? String(value || '').slice(0, 10) : `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`
  }

  function chatDayLabel(value) {
    const date = chatDate(value)
    if (Number.isNaN(date.getTime())) return ''
    const today = new Date()
    const yesterday = new Date(); yesterday.setDate(today.getDate() - 1)
    if (chatDayKey(date.toISOString()) === chatDayKey(today.toISOString())) return 'Сегодня'
    if (chatDayKey(date.toISOString()) === chatDayKey(yesterday.toISOString())) return 'Вчера'
    return new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long' }).format(date)
  }

  function toggleFaq(index) {
    haptic('light')
    openFaq = openFaq === index ? -1 : index
  }

  async function buy(plan = preferredPlan, method = 'sbp') {
    if (!plan || paymentBusy) return
    if (legacyOfferFlow && !preExpiryConfirmed) {
      paymentMessage = 'Предложение больше недоступно. Откройте все тарифы для обычного заказа.'
      return
    }
    const promoApplied = Boolean(promoQuote && promoQuote.quote_key === purchaseQuoteKey)
    const activeStage1ForPlan = Boolean(
      preExpiryOffer
      && !purchaseCustom
      && Number(plan.id) === Number(preExpiryOffer.tariff_id)
    )
    const activePilotForPlan = Boolean(
      discountPilotOffer
      && (earlyDiscount || (!purchaseCustom && Number(plan.id) === Number(discountPilotOffer.tariff_id)))
    )
    const activeDiscountForPlan = Boolean(
      discountAppliesToSelection
      && activePilotForPlan
      && discountPilotOffer?.offer_code
    )
    const currentDiscountPercent = Number(discountPilotOffer?.discount_percent || 0)
    const expectedDiscountPercent = (!earlyDiscount && offerFlowExpectedPercent) || currentDiscountPercent
    const expectedDiscountAmountCents = (!earlyDiscount && offerFlowExpectedAmountCents) || quotedDiscountCents
    if (legacyOfferFlow && offerFlowExpectsDiscount && (!activeDiscountForPlan || !discountOfferMatchesExpectation) && !promoApplied) {
      paymentMessage = 'Скидка больше недоступна. Откройте все тарифы для обычного заказа.'
      return
    }
    if (legacyOfferFlow && !activeStage1ForPlan && !activePilotForPlan) {
      paymentMessage = 'Предложение больше недоступно. Откройте все тарифы для обычного заказа.'
      return
    }
    paymentBusy = true
    paymentMessage = ''
    try {
      const createPayment = method === 'card' ? createCardPayment : createSbpPayment
      const pilotBinding = {
        discountOfferTariffId: earlyDiscount ? plan.id : discountPilotOffer?.tariff_id,
        ...(discountPilotOffer?.vpn_key_id != null ? { discountOfferVpnKeyId: discountPilotOffer.vpn_key_id } : {}),
      }
      const offerContextParts = {
        ...(legacyOfferFlow && preExpiryConfirmed && activeStage1ForPlan
          ? { offerCode: preExpiryOffer.offer_code, offerVpnKeyId: preExpiryOffer.vpn_key_id }
          : {}),
        ...(activeDiscountForPlan
          ? {
              discountOfferCode: discountPilotOffer.offer_code,
              discountOfferPercent: expectedDiscountPercent,
              discountOfferAmountCents: expectedDiscountAmountCents,
              ...pilotBinding,
            }
          : preExpiryFlowActive && preExpiryConfirmed && activePilotForPlan && !activeStage1ForPlan && !promoApplied
            ? pilotBinding
            : {}),
      }
      const offerContext = Object.keys(offerContextParts).length ? offerContextParts : null
      const effectivePromoCode = activeDiscountForPlan ? '' : promoCode.trim()
      const result = await createPayment(plan.id, purchaseDevices, purchaseLteGb, effectivePromoCode, method === 'card' && autoRenew, purchaseCustom, offerContext)
      paymentKind = 'subscription'
      paymentOrderId = result.order_id
      paymentConfirmationUrl = result.confirmation_url
      paymentState = 'awaiting'
      savePendingPayment()
      openPayment(result.confirmation_url)
      paymentMessage = 'Ожидаем подтверждение банка. Обычно это занимает несколько секунд.'
      startPaymentPolling()
    } catch (error) {
      paymentMessage = error.reason === 'payment_provider_unavailable'
        ? 'СБП временно недоступна. Попробуйте через минуту.'
        : error.reason === 'recurring_method_not_enabled'
          ? 'ЮKassa ещё подключает автопродление для выбранного способа. Выберите оплату картой или отключите автопродление.'
        : error.reason === 'offer_not_available'
          ? 'Предложение больше недоступно. Выберите актуальный тариф.'
        : error.reason === 'offer_temporarily_unavailable'
          ? 'Не удалось проверить условия скидки. Попробуйте ещё раз через минуту.'
        : error.reason === 'payment_reconciliation_pending'
          ? 'Предыдущая попытка оплаты ожидает сверки с банком. Повторите тем же способом через минуту.'
        : error.reason === 'payment_canceled'
          ? 'Предыдущий платёж был отменён банком. Попробуйте создать оплату ещё раз.'
        : 'Не удалось создать платёж. Попробуйте ещё раз.'
      if (error.reason === 'offer_not_available') await refreshTrialAccount()
    } finally { paymentBusy = false }
  }

  async function toggleDeviceLinks(id) {
    releaseConfirmId = null
    editingDeviceId = null
    if (linkDevice?.id === id) {
      linkDevice = null
      return
    }
    const pending = { id, loading: true }
    linkDevice = pending
    try {
      const { primary, reserve } = await fetchDeviceLinks(id)
      if (linkDevice === pending) linkDevice = { id, primary, reserve }
    } catch (_) {
      if (linkDevice === pending) linkDevice = { id, error: true }
    }
  }

  function startDeviceRename(device) {
    linkDevice = null
    editingDeviceId = device.id
    deviceNameDraft = device.display_name || device.model || 'Моё устройство'
    releaseConfirmId = null
  }

  async function saveDeviceName(deviceId) {
    const name = deviceNameDraft.trim()
    if (name.length < 2 || deviceActionBusy) return
    deviceActionBusy = true
    settingsError = ''
    try {
      await renameDevice(deviceId, name)
      registeredDevices = registeredDevices.map((item) =>
        item.id === deviceId ? { ...item, display_name: name } : item
      )
      editingDeviceId = null
      haptic('success')
    } catch (_) {
      settingsError = 'Не удалось переименовать устройство.'
    } finally { deviceActionBusy = false }
  }

  async function confirmRestoreDevice(device) {
    if (deviceActionBusy || !window.confirm(`Восстановить «${device.display_name || device.platform}»? Старая ссылка снова даст доступ и займёт одно место.`)) return
    deviceActionBusy = true
    restoreNotice = ''
    releaseConfirmId = null
    try {
      await restoreDevice(device)
      restoreNotice = 'Доступ восстановлен. Обновите подписку в приложении.'
      await refreshDevices()
    } catch (error) {
      restoreNotice = error.reason === 'device_limit' ? 'Все места заняты.' : 'Не удалось восстановить доступ. Проверьте список устройств.'
      await refreshDevices()
    } finally { deviceActionBusy = false }
  }

  async function confirmReleaseDevice(deviceId) {
    linkDevice = null
    if (releaseConfirmId !== deviceId) {
      releaseConfirmId = deviceId
      editingDeviceId = null
      haptic('warning')
      return
    }
    if (deviceActionBusy) return
    deviceActionBusy = true
    settingsError = ''
    try {
      await releaseDevice(deviceId)
      registeredDevices = registeredDevices.filter((item) => item.id !== deviceId)
      restoreNotice = ''
      await refreshDevices()
      releaseConfirmId = null
      haptic('success')
    } catch (_) {
      settingsError = 'Не удалось освободить слот устройства.'
    } finally { deviceActionBusy = false }
  }

  function importToHapp() {
    if (!subKey?.import_url) return
    haptic('medium')
    openExternal(subKey.import_url)
  }

  function savePendingPayment() {
    if (!paymentOrderId) return
    localStorage.setItem('arcvpn-pending-payment', JSON.stringify({
      orderId: paymentOrderId,
      kind: paymentKind,
      confirmationUrl: paymentConfirmationUrl,
      addonLteGb: addonsOpen ? addonLteGb : 0,
      addonDevices: addonsOpen ? addonDevices : 0,
      savedAt: Date.now(),
    }))
  }

  function clearPendingPayment() {
    localStorage.removeItem('arcvpn-pending-payment')
    const url = new URL(window.location.href)
    if (url.searchParams.has('payment')) {
      url.searchParams.delete('payment')
      history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`)
    }
  }

  function startPaymentPolling(runImmediately = false) {
    clearInterval(paymentPoll)
    if (!paymentOrderId || ['success', 'canceled', 'review'].includes(paymentState)) return
    if (runImmediately) checkPayment(true)
    paymentPoll = setInterval(() => checkPayment(true), 4000)
  }

  function reopenPayment() {
    if (paymentConfirmationUrl) openPayment(paymentConfirmationUrl)
    startPaymentPolling(true)
  }

  async function checkPayment(silent = false) {
    if (!paymentOrderId || paymentChecking) return
    paymentChecking = true
    if (!silent) paymentMessage = 'Проверяем платёж…'
    try {
      const result = await fetchSbpPayment(paymentOrderId)
      if (result.offer_code === 'email_paid_trial') {
        if (paymentKind !== 'trial') paidTrialDismissed = false
        paymentKind = 'trial'
        purchaseOpen = false
      }
      if (result.applied) {
        paymentState = 'success'
        paymentMessage = paymentKind === 'trial' ? 'Standard активирован на 7 дней. Теперь подключим ваше устройство.' : paymentKind === 'addon' ? 'Докупка активирована и уже доступна.' : 'Подписка обновлена и уже готова к работе.'
        clearInterval(paymentPoll)
        clearPendingPayment()
        haptic('success')
        await Promise.all([loadStatus({ force: true }), refreshDevices(), refreshTrialAccount()])
      } else if (result.review_required || result.fulfillment_status === 'manual_review') {
        paymentState = 'review'
        paymentMessage = 'Деньги получены. Поддержка проверит выдачу подписки — повторно платить не нужно.'
        clearInterval(paymentPoll)
        clearPendingPayment()
        haptic('warning')
      } else {
        paymentState = result.status === 'canceled' ? 'canceled' : 'awaiting'
        paymentMessage = result.status === 'canceled'
          ? 'Банк отменил платёж. Можно создать новый.'
          : 'Ожидаем подтверждение банка. Оставьте этот экран открытым.'
        if (paymentState === 'canceled') {
          clearInterval(paymentPoll)
          clearPendingPayment()
          await refreshTrialAccount()
        }
      }
    } catch (_) {
      paymentState = 'awaiting'
      paymentMessage = 'Связь с банком задерживается. Проверка продолжится автоматически.'
    } finally { paymentChecking = false }
  }

  async function refreshTrialAccount() {
    try { account = await fetchAccount() } catch (_) {}
  }

  function finishTrialPayment(connect = false) {
    resetPayment()
    paidTrialDismissed = true
    if (connect) openConnect()
  }

  function changeLoginEmail() {
    emailStep = 'email'
    emailCode = ''
    emailMessage = ''
    localStorage.removeItem('arcvpn-email-flow')
  }

  function resetPayment() {
    clearInterval(paymentPoll)
    clearPendingPayment()
    paymentOrderId = ''
    paymentConfirmationUrl = ''
    paymentState = 'idle'
    paymentKind = 'subscription'
    paymentMessage = ''
  }

  async function buyAddon(method = 'sbp') {
    if (addonBusy) return
    addonBusy = method
    paymentMessage = ''
    try {
      const result = await createAddonPayment(addonLteGb, addonDevices, method)
      paymentKind = 'addon'
      paymentOrderId = result.order_id
      paymentConfirmationUrl = result.confirmation_url
      paymentState = 'awaiting'
      savePendingPayment()
      openPayment(result.confirmation_url)
      paymentMessage = 'Ожидаем подтверждение банка. После оплаты докупка применится автоматически.'
      startPaymentPolling()
    } catch (_) {
      paymentMessage = 'Не удалось создать платёж. Попробуйте ещё раз.'
    } finally { addonBusy = '' }
  }

  function addonPurchaseAction() {
    if (!addonTotalRub) return
    if (paymentState === 'awaiting') return reopenPayment()
    if (paymentState === 'canceled') resetPayment()
    paymentMethodOpen = true
    selectedPaymentMethod = 'sbp'
    haptic('light')
  }

  function purchaseAction() {
    if (paymentState === 'success') return closePurchase()
    if (paymentState === 'review') {
      purchaseOpen = false
      return openSupport()
    }
    if (paymentState === 'awaiting') return reopenPayment()
    if (paymentState === 'canceled') {
      resetPayment()
      if (legacyOfferFlow && !preExpiryConfirmed) return
    }
    if (legacyOfferFlow && !preExpiryConfirmed) return
    confirmedCheckoutPrice = checkoutPrice()
    paymentMethodOpen = true
    selectedPaymentMethod = 'sbp'
    haptic('light')
  }

  function checkoutPrice() {
    return { amount: purchaseTotalCents, discount: discountAppliesToSelection ? Number(discountPilotOffer?.discount_percent) : 0 }
  }

  function confirmPaymentMethod() {
    paymentMethodOpen = false
    if (addonsOpen) return buyAddon(selectedPaymentMethod)
    const price = checkoutPrice()
    if (confirmedCheckoutPrice && (confirmedCheckoutPrice.amount !== price.amount || confirmedCheckoutPrice.discount !== price.discount)) {
      paymentMessage = 'Условия изменились. Проверьте сумму и подтвердите оплату ещё раз.'
      return
    }
    return buy(selectedPlan, selectedPaymentMethod)
  }

  async function editPromo() {
    promoQuote = null
    promoMessage = ''
    await tick()
    if (paymentMethodOpen) confirmedCheckoutPrice = checkoutPrice()
  }

  async function applyPromocode() {
    if (!selectedPlan || promoBusy || !promoCode.trim()) return
    promoBusy = true
    promoMessage = ''
    try {
      const quote = await validatePromocode(selectedPlan.id, promoCode.trim(), purchaseDevices, purchaseLteGb, purchaseCustom, purchaseBaseRub)
      promoQuote = { ...quote, quote_key: purchaseQuoteKey }
      promoCode = quote.code
      promoMessage = `Скидка ${quote.discount_label}: −${rub(quote.discount_rub)}`
      haptic('success')
    } catch (error) {
      promoQuote = null
      promoMessage = ({
        promocode_not_found: 'Промокод не найден.', promocode_disabled: 'Промокод отключён.',
        promocode_expired: 'Срок действия промокода истёк.', promocode_exhausted: 'Промокод уже исчерпан.',
        promocode_already_used: 'Вы уже использовали этот промокод.',
        offer_not_available: 'Персональная скидка недоступна или её срок истёк.',
      })[error.reason] || 'Промокод не удалось применить.'
      haptic('warning')
    } finally {
      promoBusy = false
      await tick()
      if (paymentMethodOpen) confirmedCheckoutPrice = checkoutPrice()
    }
  }

  function closePaymentBackdrop(event) {
    if (event.target === event.currentTarget) paymentMethodOpen = false
  }

  function paymentBackdropKey(event) {
    if (event.key === 'Escape' || (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' '))) {
      event.preventDefault()
      paymentMethodOpen = false
    }
  }

  function openPurchase() {
    haptic('medium')
    preExpiryFlowActive = false
    offerFlowExpectsDiscount = false
    offerFlowExpectedPercent = 0
    offerFlowExpectedAmountCents = 0
    purchaseOpen = true
    selectedPlanId ||= preferredPlan?.id || plans[0]?.id || null
    window.scrollTo({ top: 0, behavior: 'instant' })
  }

  function openPreExpiryOffer() {
    haptic('light')
    preExpiryUnavailableMessage = ''
    if (earlyDiscount) return openPurchase()
    if (preExpiryOffer) {
      trackTrialPreExpiryEvent('clicked', 'webapp')
    }
    preExpiryFlowActive = Boolean(preExpiryOffer || discountPilotOffer)
    offerFlowExpectsDiscount = hasFirstPurchaseDiscount
    offerFlowExpectedPercent = hasFirstPurchaseDiscount ? Number(discountPilotOffer?.discount_percent || 0) : 0
    offerFlowExpectedAmountCents = hasFirstPurchaseDiscount ? discountFinalCents : 0
    selectedProduct = 'standard'
    requestedPlanMonths = 1
    purchaseCustom = false
    purchaseOpen = true
    if (!$tariffs.data) loadTariffs({ force: true })
  }

  function openGenericCatalog() {
    haptic('light')
    preExpiryFlowActive = false
    offerFlowExpectsDiscount = false
    offerFlowExpectedPercent = 0
    offerFlowExpectedAmountCents = 0
    preExpiryUnavailableMessage = ''
    requestedPlanMonths = 0
    purchaseCustom = false
    selectedProduct = 'standard'
    selectedPlanId = preferredPlan?.id || plans[0]?.id || null
    purchaseOpen = true
  }

  function closePurchase() {
    preExpiryFlowActive = false
    offerFlowExpectsDiscount = false
    offerFlowExpectedPercent = 0
    offerFlowExpectedAmountCents = 0
    if (paymentState === 'success') resetPayment()
    haptic('light')
    purchaseOpen = false
    paymentMethodOpen = false
    purchaseCustom = false
  }

  function openCustomTariff() {
    preExpiryFlowActive = false
    offerFlowExpectsDiscount = false
    offerFlowExpectedPercent = 0
    offerFlowExpectedAmountCents = 0
    purchaseCustom = true
    customMonths = Number(selectedPlan?.period_months || 3)
    customDevices = Number(selectedPlan?.device_limit || 3)
    customLteGb = [0, 15, 30, 45, 75, 115, 175, 225, 500].includes(Number(selectedPlan?.lte_quota_gb))
      ? Number(selectedPlan?.lte_quota_gb) : 45
    clearCustomQuote()
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  function closeCustomTariff() {
    purchaseCustom = false
    clearCustomQuote()
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  function clearCustomQuote() {
    promoQuote = null
    promoMessage = promoCode ? 'Примените промокод заново после изменения тарифа.' : ''
  }

  function setCustomPeriod(months) {
    selectionHaptic()
    customMonths = months
    clearCustomQuote()
  }

  function setCustomDevices(value) {
    customDevices = Math.min(15, Math.max(1, Number(value)))
    clearCustomQuote()
  }

  function setCustomLte(value) {
    selectionHaptic()
    customLteGb = Number(value)
    clearCustomQuote()
  }

  function customTariffPrice(catalog, months, devices, lteGb) {
    const prices = Object.fromEntries(catalog
      .filter((plan) => Number(plan.period_months) === Number(months))
      .map((plan) => [plan.product_code, Number(plan.price_rub || 0)]))
    if (!prices.economy || !prices.standard || !prices.family) return 0
    const standardDelta = prices.standard - prices.economy
    const familyDelta = prices.family - prices.economy
    const deviceRate = standardDelta / 5
    const firstBypassRate = (standardDelta - deviceRate) / 45
    const upperBypassRate = (familyDelta - 6 * deviceRate - 45 * firstBypassRate) / 70
    if (firstBypassRate < 0 || upperBypassRate < deviceRate / 40) return 0
    const bypassPart = Math.min(Number(lteGb), 45) * firstBypassRate + Math.max(0, Number(lteGb) - 45) * upperBypassRate
    const basePrice = Math.max(1, Math.round(prices.economy + (Number(devices) - 2) * deviceRate + bypassPart))
    const anchor = Number(devices) === 2 && Number(lteGb) === 0 ? 'economy'
      : Number(devices) === 3 && Number(lteGb) === 45 ? 'standard'
      : Number(devices) === 8 && Number(lteGb) === 115 ? 'family'
      : ''
    if (anchor) return prices[anchor]
    let customPrice = Math.ceil(basePrice * 1.08)
    if (Number(lteGb) > 0) customPrice = Math.max(customPrice, 100 * Number(months))
    if (Number(devices) <= 3 && Number(lteGb) <= 45) customPrice = Math.min(customPrice, prices.standard - 1)
    if (Number(devices) <= 8 && Number(lteGb) <= 115) customPrice = Math.min(customPrice, prices.family - 1)
    return customPrice
  }

  function choosePlan(id) {
    selectionHaptic()
    if (earlyDiscount) requestedPlanMonths = 0
    if (legacyOfferFlow && (!activeOfferTarget || Number(id) !== Number(activeOfferTarget.tariff_id))) {
      preExpiryFlowActive = false
      offerFlowExpectsDiscount = false
      offerFlowExpectedPercent = 0
      offerFlowExpectedAmountCents = 0
    }
    selectedPlanId = id
    promoQuote = null
    promoMessage = promoCode ? 'Примените промокод заново для выбранного периода.' : ''
  }

  function chooseProduct(code) {
    const period = Number(selectedPlan?.period_months || purchaseMonths || 1)
    selectedProduct = code
    const match = plans.find((plan) => plan.product_code === code && Number(plan.period_months) === period)
      || plans.find((plan) => plan.product_code === code)
    if (match) choosePlan(match.id)
  }

  function movePlan(direction) {
    if (!productPlans.length) return
    const currentIndex = Math.max(0, productPlans.findIndex((plan) => plan.id === selectedPlanId))
    const nextIndex = Math.min(productPlans.length - 1, Math.max(0, currentIndex + direction))
    if (nextIndex === currentIndex) return
    choosePlan(productPlans[nextIndex].id)
    requestAnimationFrame(() => {
      planStrip?.querySelector(`[data-plan-index="${nextIndex}"]`)?.scrollIntoView({
        behavior: 'smooth',
        block: 'nearest',
        inline: 'center',
      })
    })
  }

  function planMonthly(plan) {
    const months = Math.max(1, Number(plan?.period_months) || Math.round(Number(plan?.duration_days || 30) / 30))
    return Math.floor(Number(plan?.price_rub || 0) / months)
  }

  function planBadge(plan) {
    const months = Math.max(1, Math.round(Number(plan?.duration_days || 30) / 30))
    if (months === 3) return 'Популярный'
    if (months === 12) return 'Лучшая цена'
    return ''
  }

  function planPeriod(plan) {
    const months = Math.max(1, Number(plan?.period_months) || Math.round(Number(plan?.duration_days || 30) / 30))
    return `${months} ${months === 1 ? 'месяц' : months >= 2 && months <= 4 ? 'месяца' : 'месяцев'}`
  }

  function rub(value) {
    return `${Math.round(Number(value) || 0).toLocaleString('ru-RU')} ₽`
  }

  function rubFromCents(cents) {
    const value = Math.round(Number(cents) || 0)
    const rubPart = Math.trunc(value / 100)
    const kopPart = Math.abs(value % 100)
    if (kopPart === 0) return `${rubPart.toLocaleString('ru-RU')} ₽`
    return `${rubPart.toLocaleString('ru-RU')},${String(kopPart).padStart(2, '0')} ₽`
  }

  function discountedSubscriptionCents(baseCents, percent) {
    const discountCents = Math.min(Math.max(0, baseCents - 100), Math.round(baseCents * Number(percent || 0) / 100))
    return Math.max(0, baseCents - discountCents)
  }

  function scheduleDiscountRefresh(value, pending) {
    clearTimeout(discountRefreshTimer)
    if (!value || pending) return
    const deadline = Date.parse(/Z$|[+-]\d{2}:\d{2}$/.test(value) ? value : value.replace(' ', 'T') + 'Z')
    if (!Number.isFinite(deadline) || deadline <= Date.now()) return
    discountRefreshTimer = setTimeout(() => refreshTrialAccount(), deadline - Date.now() + 1000)
  }

  function openConnect() {
    haptic('medium')
    connectStage = 'device'
    connectOpen = true
  }

  function closeConnect() {
    haptic('light')
    connectOpen = false
  }

  function chooseDevice(id) {
    selectionHaptic()
    selectedDevice = id
    connectStage = 'app'
  }

  function chooseConnectApp(id) {
    selectionHaptic()
    selectedConnectApp = id
  }

  function installConnectApp() {
    const url = currentConnectApp?.stores?.[selectedDevice] || currentConnectApp?.stores?.iphone
    if (url) openExternal(url)
  }

  function importSelectedApp() {
    if (!subKey?.import_url) return
    if (selectedConnectApp === 'happ') {
      importToHapp()
      return
    }
    // Keep navigation synchronous on iOS. Both clients register on the same origin.
    const bridge = new URL(subKey.import_url)
    bridge.searchParams.set('client', 'incy')
    openExternal(bridge.href)
  }

  async function loadSupportMessages() {
    if (supportFetchBusy) return
    supportFetchBusy = true
    supportLastPoll = Date.now()
    const managerRevision = supportManagerRevision
    const followLatest = !supportMessages.length || !supportHistory || supportHistory.scrollHeight - supportHistory.scrollTop - supportHistory.clientHeight < 80
    try {
      const after = supportMessages.at(-1)?.id || 0
      const result = await fetchSupportMessages(after)
      if (!supportManagerBusy && managerRevision === supportManagerRevision) {
        supportAiEnabled = Boolean(result.ai?.enabled)
        supportAiPending = Boolean(result.ai?.pending)
        supportAiHandoff = Boolean(result.ai?.handoff)
        if (supportManagerMessageId !== result.manager_message_id) supportManagerError = ''
        supportManagerMessageId = result.manager_message_id ?? null
        supportManagerRequested = Boolean(result.manager_requested)
      }
      const incoming = result.messages || []
      const known = new Set(supportMessages.map((item) => item.id))
      supportMessages = [...supportMessages, ...incoming.filter((item) => !known.has(item.id))]
      if (!supportSendFailed) supportError = ''
      if (incoming.length && followLatest) await scrollChatToLatest()
    } catch (_) { if (!supportSendFailed) supportError = 'Не удалось обновить диалог.' }
    finally { supportFetchBusy = false }
  }

  async function scrollChatToLatest() {
    await tick()
    supportHistory?.scrollTo({ top: supportHistory.scrollHeight, behavior: reducedMotion ? 'instant' : 'smooth' })
  }

  function openSupport() {
    haptic('light')
    active = 'support'
    supportChatOpen = true
    supportLoading = true
    loadSupportMessages().finally(() => supportLoading = false)
    clearInterval(supportPoll)
    supportPoll = setInterval(() => {
      if (document.visibilityState === 'visible' && (supportAiPending || Date.now() - supportLastPoll >= 5000)) loadSupportMessages()
    }, 1000)
  }

  function closeSupportChat() {
    supportTopicOpen = false
    supportChatOpen = false
    clearInterval(supportPoll)
    supportPoll = null
  }

  async function inviteSupportManager(messageId) {
    if (supportManagerBusy || supportManagerRequested || supportBusy) return
    supportManagerBusy = true
    supportManagerRevision += 1
    supportManagerError = ''
    try {
      const result = await requestSupportManager(messageId)
      supportManagerRequested = Boolean(result.manager_requested)
      supportAiPending = Boolean(result.ai?.pending)
      supportAiHandoff = Boolean(result.ai?.handoff)
      haptic('light')
    } catch (_) {
      supportManagerError = 'Не удалось позвать менеджера. Попробуйте ещё раз.'
    } finally {
      supportManagerBusy = false
      supportManagerRevision += 1
      supportLastPoll = 0
    }
  }

  async function submitSupportMessage(bodyOverride = '') {
    const body = typeof bodyOverride === 'string' && bodyOverride.trim()
      ? bodyOverride.trim()
      : supportInput.trim()
    if (!body || supportBusy) return
    supportBusy = true
    supportError = ''
    supportSendFailed = false
    try {
      const result = await sendSupportMessage(body)
      supportAiEnabled = Boolean(result.ai?.enabled)
      supportAiPending = Boolean(result.ai?.pending)
      supportAiHandoff = Boolean(result.ai?.handoff)
      const known = new Set(supportMessages.map((item) => item.id))
      const incoming = [result.message, result.assistant_message].filter(Boolean)
      supportMessages = [...supportMessages, ...incoming.filter((item) => !known.has(item.id))]
      supportInput = ''
      supportLastPoll = 0
      await scrollChatToLatest()
      haptic('light')
    } catch (error) {
      supportSendFailed = true
      supportError = error.reason === 'try_later' ? 'Слишком много сообщений. Подождите минуту.' : 'Сообщение не отправлено. Попробуйте ещё раз.'
    } finally { supportBusy = false }
  }

  async function chooseSupportTopic(topic) {
    selectionHaptic()
    supportInput = (supportInput.trim() ? `${supportInput.trim()}\n\n${topic.draft}` : topic.draft).slice(0,2000)
    supportTopicOpen = false
    await tick()
    supportComposer?.focus({ preventScroll:true })
  }

  onDestroy(() => {
    clearInterval(supportPoll)
    clearInterval(paymentPoll)
    clearTimeout(discountRefreshTimer)
    window.removeEventListener('focus', handlePaymentResume)
    document.removeEventListener('visibilitychange', handlePaymentResume)
    setNativeBackHandler(null)
    motionPreference?.removeEventListener('change', syncMotion)
  })

  function handlePaymentResume() {
    if (document.visibilityState === 'hidden') return
    if (!paymentOrderId) {
      if (purchaseOpen || earlyDiscount) refreshTrialAccount()
      return
    }
    checkPayment(true)
    startPaymentPolling()
  }

  function productTitle(code) {
    return ({ economy: 'Эконом', standard: 'Стандарт', family: 'Семейный' })[code] || 'Стандарт'
  }

  function productDescription(plan) {
    const code = plan?.product_code || selectedProduct
    const quota = plan?.lte_quota_gb ?? (code === 'economy' ? 0 : code === 'family' ? 115 : 45)
    const devices = plan?.device_limit ?? (code === 'economy' ? 2 : code === 'family' ? 8 : 3)
    return [['Основной трафик', 'Безлимит'], ['Обход глушилок', quota ? `${quota} ГБ` : 'Не включён'], ['Устройства', `До ${devices}`]]
  }

  onMount(() => {
    motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)')
    motionPreference.addEventListener('change', syncMotion)
    paidTrialDismissed = localStorage.getItem('arcvpn-paid-trial-dismissed') === '1'
    try {
      const pendingEmail = JSON.parse(localStorage.getItem('arcvpn-email-flow') || 'null')
      if (pendingEmail?.email && pendingEmail?.purpose && Date.now() - Number(pendingEmail.requestedAt) < 10 * 60 * 1000) {
        emailInput = pendingEmail.email
        emailAuthMode = pendingEmail.purpose === 'register' ? 'register' : 'login'
        emailStep = 'code'
        emailMessage = 'Код уже отправлен. Введите его из письма.'
      } else {
        localStorage.removeItem('arcvpn-email-flow')
      }
    } catch (_) {
      localStorage.removeItem('arcvpn-email-flow')
    }
    const pageUrl = new URL(window.location.href)
    const returnedOrderId = pageUrl.searchParams.get('payment')
    const requestedScreen = pageUrl.searchParams.get('screen') || (pageUrl.hash === '#connect' ? 'connect' : '')
    const requestedProduct = pageUrl.searchParams.get('product')
    const requestedMonths = Number(pageUrl.searchParams.get('months') || 0)
    const offerEntry = pageUrl.searchParams.get('offer_entry')
    if (offerEntry === 'trial_first_purchase' || offerEntry === 'first_purchase_discount_15') {
      purchaseOpen = true
      pageUrl.searchParams.delete('offer_entry')
      window.history.replaceState({}, '', `${pageUrl.pathname}${pageUrl.search}${pageUrl.hash}`)
    } else if (offerEntry === 'trial_pre_expiry_tg') {
      preExpiryUnavailableMessage = ''
      preExpiryFlowActive = true
      offerFlowExpectsDiscount = false
      offerFlowExpectedPercent = 0
      offerFlowExpectedAmountCents = 0
      selectedProduct = 'standard'
      requestedPlanMonths = 1
      purchaseCustom = false
      purchaseOpen = true
      trackTrialPreExpiryEvent('clicked', 'telegram')
      pageUrl.searchParams.delete('offer_entry')
      window.history.replaceState({}, '', `${pageUrl.pathname}${pageUrl.search}${pageUrl.hash}`)
    } else if (offerEntry === 'first_purchase_discount_10' || offerEntry === 'first_purchase_discount_10_reminder') {
      preExpiryUnavailableMessage = ''
      preExpiryFlowActive = true
      offerFlowExpectsDiscount = true
      offerFlowExpectedPercent = 10
      offerFlowExpectedAmountCents = 0
      selectedProduct = 'standard'
      requestedPlanMonths = 1
      purchaseCustom = false
      purchaseOpen = true
      if (offerEntry === 'first_purchase_discount_10') {
        trackTrialPreExpiryEvent('clicked', 'telegram')
      }
      pageUrl.searchParams.delete('offer_entry')
      window.history.replaceState({}, '', `${pageUrl.pathname}${pageUrl.search}${pageUrl.hash}`)
    } else if (offerEntry === 'first_purchase_discount_20') {
      preExpiryUnavailableMessage = ''
      preExpiryFlowActive = true
      offerFlowExpectsDiscount = true
      offerFlowExpectedPercent = 20
      offerFlowExpectedAmountCents = 0
      selectedProduct = 'standard'
      requestedPlanMonths = 1
      purchaseCustom = false
      purchaseOpen = true
      pageUrl.searchParams.delete('offer_entry')
      window.history.replaceState({}, '', `${pageUrl.pathname}${pageUrl.search}${pageUrl.hash}`)
    }
    if (pageUrl.searchParams.get('offer') === 'trial_winback') {
      selectedProduct = 'standard'
      requestedPlanMonths = 3
      promoCode = 'ARCTRIAL20'
      autoRenew = false
      offerAutoApply = true
    }
    if (['economy','standard','family'].includes(requestedProduct)) selectedProduct = requestedProduct
    if ([1,3,6,12].includes(requestedMonths)) {
      customMonths = requestedMonths
      requestedPlanMonths = requestedMonths
    }
    if (requestedScreen === 'tariffs') purchaseOpen = true
    if (requestedScreen === 'connect') connectOpen = true
    if (requestedScreen === 'addons') {
      addonsOpen = true
      if (pageUrl.searchParams.get('addon') === 'devices') addonDevices = Math.min(1, Math.max(0, 15 - deviceLimit))
    }
    if (requestedScreen === 'devices' || requestedScreen === 'billing' || requestedScreen === 'email') {
      active = 'settings'
      openSettingsPage(requestedScreen)
    } else if (requestedScreen === 'custom-tariff') {
      purchaseOpen = true
      purchaseCustom = true
    }
    let saved = null
    try {
      saved = JSON.parse(localStorage.getItem('arcvpn-pending-payment') || 'null')
    } catch (_) {
      localStorage.removeItem('arcvpn-pending-payment')
    }
    if (saved?.savedAt && Date.now() - Number(saved.savedAt) > 48 * 60 * 60 * 1000) {
      localStorage.removeItem('arcvpn-pending-payment')
      saved = null
    }
    const restoredOrderId = returnedOrderId || saved?.orderId
    if (restoredOrderId) {
      if (addonsOpen) {
        addonLteGb = Number(saved?.addonLteGb || 0)
        addonDevices = Number(saved?.addonDevices || 0)
      }
      paymentKind = saved?.kind || (addonsOpen ? 'addon' : 'subscription')
      if (paymentKind === 'trial') paidTrialDismissed = false
      paymentOrderId = restoredOrderId
      paymentConfirmationUrl = saved?.confirmationUrl || ''
      paymentState = 'awaiting'
      paymentMessage = 'Проверяем подтверждение банка…'
      if (!addonsOpen && paymentKind !== 'trial') purchaseOpen = true
      startPaymentPolling(true)
    }
    window.addEventListener('focus', handlePaymentResume)
    document.addEventListener('visibilitychange', handlePaymentResume)
  })
</script>

<svelte:window on:resize={positionSupportTopics} />

<div class="flow-preview" class:telegram-webapp={isTelegramWebApp} class:login-mode={$status.error === 'unauthorized'}>
  <div class="aurora" aria-hidden="true">
    <i class="aurora-blob blob-one"></i>
    <i class="aurora-blob blob-two"></i>
    <i class="aurora-blob blob-three"></i>
  </div>
  <div class="grain" aria-hidden="true"></div>
  {#if !purchaseOpen && !addonsOpen && !supportChatOpen && settingsPage !== 'main'}
    <button class="desktop-back system-back" class:telegram-mobile-hidden={isTelegramWebApp} aria-label="Назад" on:click={handleNativeBack}>
      <ArcIcon name="back" size={20} weight="bold" />
    </button>
  {/if}

  {#key screenKey}
    <main in:fly={{ y: reducedMotion ? 0 : 10, duration: reducedMotion ? 0 : 240, easing: cubicOut }}>
      {#if addonsOpen}
        <section class="screen purchase-screen addons-screen" aria-label="Докупка">
          <header class="purchase-toolbar"><button class="purchase-back system-back" class:telegram-mobile-hidden={isTelegramWebApp} aria-label="Назад" on:click={handleNativeBack}><ArcIcon name="back" size={20} weight="bold" /></button><h1>Трафик и устройства</h1></header>
          <section class="addon-block"><h2>Трафик на обход глушилок</h2><div class="addon-grid">
            {#each [[5,20],[15,35],[30,60],[45,90],[75,175],[115,290]] as pack}
              <button class:active={addonLteGb===pack[0]} aria-pressed={addonLteGb===pack[0]} disabled={Boolean(addonBusy)} on:click={() => addonLteGb=addonLteGb===pack[0]?0:pack[0]}><b>{pack[0]} ГБ</b><span>{pack[1]} ₽</span></button>
            {/each}
          </div><small>Докупленные ГБ действуют месяц с момента активации докупки.</small></section>
          <section class="addon-block"><h2>Устройства</h2><div class="device-stepper"><button aria-label="Уменьшить количество устройств" disabled={addonDevices<=0||Boolean(addonBusy)} on:click={() => addonDevices--}>−</button><strong>{addonDevices}</strong><button aria-label="Увеличить количество устройств" disabled={addonDevices>=addonDeviceMax||Boolean(addonBusy)} on:click={() => addonDevices++}>+</button></div><small>25 ₽ за устройство · максимум 15 устройств в подписке.</small></section>
          <section class="purchase-total"><div class="total-row"><span>Выбрано</span><small>{addonLteGb ? `${addonLteGb} ГБ` : 'без трафика'} · {addonDevices} устр.</small></div><button disabled={!addonTotalRub||Boolean(addonBusy)} on:click={addonPurchaseAction}><span>{paymentState==='awaiting'?'Открыть оплату снова':addonTotalRub?'Выбрать способ оплаты':'Выберите трафик или устройство'}</span>{#if addonTotalRub}<strong>{rub(addonTotalRub)}</strong>{/if}</button></section>
          {#if paymentMessage}<p class="purchase-error" role="status">{paymentMessage}</p>{/if}
          {#if paymentMethodOpen}
            <div class="payment-method-backdrop" role="button" tabindex="0" aria-label="Закрыть выбор способа оплаты" on:click={closePaymentBackdrop} on:keydown={paymentBackdropKey} transition:fade={{duration: reducedMotion ? 0 : 140}}><section class="payment-method-sheet" role="dialog" aria-modal="true" aria-labelledby="addon-payment-title" use:dialogFocus={() => paymentMethodOpen=false} transition:fly={{y:28,duration: reducedMotion ? 0 : 220,easing:cubicOut}}><header><h2 id="addon-payment-title">Способ оплаты</h2><button aria-label="Закрыть" on:click={() => paymentMethodOpen=false}>×</button></header><div class="payment-options"><button class:active={selectedPaymentMethod==='sbp'} on:click={() => selectedPaymentMethod='sbp'}><i><img class="pay-symbol sbp" src={`${import.meta.env.BASE_URL}assets/payments/sbp.svg`} alt="" /></i><span><b>СБП</b><small>Через приложение вашего банка</small></span><em>{#if selectedPaymentMethod==='sbp'}<ArcIcon name="check" size={15} weight="bold" />{/if}</em></button><button class:active={selectedPaymentMethod==='card'} on:click={() => selectedPaymentMethod='card'}><i><svg class="pay-symbol card" viewBox="0 0 32 32" aria-hidden="true"><rect x="4" y="7" width="24" height="18" rx="5"/><path d="M4 13h24M9 20h7"/></svg></i><span><b>Картой</b><small>Мир, Visa и Mastercard</small></span><em>{#if selectedPaymentMethod==='card'}<ArcIcon name="check" size={15} weight="bold" />{/if}</em></button></div><button class="method-confirm" disabled={Boolean(addonBusy)} on:click={confirmPaymentMethod}>Оплатить {selectedPaymentMethod==='sbp'?'через СБП':'картой'} · {rub(addonTotalRub)}</button></section></div>
          {/if}
        </section>
      {:else if purchaseOpen}
        <section class="screen purchase-screen" aria-label="Покупка подписки">
          <header class="purchase-toolbar">
            <button class="purchase-back system-back" class:telegram-mobile-hidden={isTelegramWebApp} aria-label="Назад" on:click={handleNativeBack}><ArcIcon name="back" size={20} weight="bold" /></button>
            <h1>{purchaseCustom ? 'Свой тариф' : 'Подписка'}</h1>
          </header>

          {#if preExpiryLoading}
            <section class="pre-expiry-gate" role="status" data-testid="trial-pre-expiry-loading">
              <i class="payment-spinner"></i>
              <div>
                <strong>Проверяем предложение…</strong>
                <p>Загружаем данные аккаунта и актуальную цену тарифа.</p>
              </div>
            </section>
          {:else if preExpiryBlocked}
            <section class="pre-expiry-gate is-blocked" role="alert" data-testid="trial-pre-expiry-unavailable">
              <div>
                <strong>Предложение больше недоступно</strong>
                <p>{!serverStandardMonthlyPlan ? 'Месячный тариф «Стандарт» сейчас недоступен.' : 'Срок действия предложения закончился или условия подписки изменились.'}</p>
              </div>
              <button class="pre-expiry-catalog-btn" type="button" data-testid="trial-pre-expiry-open-catalog" on:click={openGenericCatalog}>
                Открыть все тарифы
              </button>
            </section>
          {:else if purchaseCustom}
            <section class="custom-builder" aria-label="Настройка своего тарифа">
              <div class="custom-control">
                <header><span>Срок подписки</span><strong>{customMonths} {customMonths === 1 ? 'месяц' : customMonths < 5 ? 'месяца' : 'месяцев'}</strong></header>
                <div class="custom-options periods" role="group" aria-label="Срок подписки">
                  {#each [1,3,6,12] as months}<button class:active={customMonths===months} aria-pressed={customMonths===months} on:click={() => setCustomPeriod(months)}>{months} мес.</button>{/each}
                </div>
              </div>
              <div class="custom-control device-control">
                <header><span>Количество устройств</span><strong>{customDevices}</strong></header>
                <div class="device-stepper">
                  <button aria-label="Уменьшить количество устройств" disabled={customDevices<=1} on:click={() => setCustomDevices(Number(customDevices)-1)}>−</button>
                  <input aria-label="Количество устройств" type="range" min="1" max="15" step="1" bind:value={customDevices} on:change={() => setCustomDevices(customDevices)} />
                  <button aria-label="Увеличить количество устройств" disabled={customDevices>=15} on:click={() => setCustomDevices(Number(customDevices)+1)}>+</button>
                </div>
                <small>До {customDevices} {customDevices === 1 ? 'устройства' : 'устройств'} одновременно.</small>
              </div>
              <div class="custom-control">
                <header><span>Обход глушилок</span><strong>{customLteGb ? `${customLteGb} ГБ` : 'Не нужен'}</strong></header>
                <div class="custom-options traffic" role="group" aria-label="Трафик обхода глушилок">
                  {#each [0,15,30,45,75,115,175,225,500] as gb}<button class:active={customLteGb===gb} aria-pressed={customLteGb===gb} on:click={() => setCustomLte(gb)}>{gb ? `${gb} ГБ` : '0 ГБ'}</button>{/each}
                </div>
                <small>Основной трафик остаётся безлимитным на любом варианте.</small>
              </div>
              <section class="custom-quote" aria-label="Ваш тариф" aria-live="polite">
                <h2>Ваш тариф</h2>
                <dl class="custom-summary">
                  <div><dt>Срок</dt><dd>{customMonths} мес.</dd></div>
                  <div><dt>Устройства</dt><dd>{customDevices}</dd></div>
                  <div><dt>Обход</dt><dd>{customLteGb} ГБ</dd></div>
                </dl>
                <div class="custom-total">
                  <div class="custom-price">
                    <div class="custom-amount"><strong>{discountAppliesToSelection ? rubFromCents(quotedDiscountCents) : rub(customBaseRub)}</strong>{#if discountAppliesToSelection}<del>{rub(customBaseRub)}</del>{:else if customMonths > 1 && customSavingsRub > 0}<del>{rub(customComparisonRub)}</del>{/if}</div>
                  </div>
                  <span class="custom-monthly">{rub(Math.round((discountAppliesToSelection ? quotedDiscountCents / 100 : customBaseRub)/customMonths))} / мес</span>
                </div>
              </section>
            </section>
          {:else}
            <nav class="product-switch" aria-label="Выбор тарифа">
              {#each [['economy','Эконом'],['standard','Стандарт'],['family','Семейный']] as product}
                <button class:active={selectedProduct===product[0]} aria-pressed={selectedProduct===product[0]} on:click={()=>chooseProduct(product[0])}>{product[1]}</button>
              {/each}
            </nav>
            {#if plans.length}
              <div class="plan-viewport">
                <button class="plan-arrow previous" aria-label="Предыдущий период" disabled={productPlans.findIndex((plan) => plan.id === selectedPlanId) <= 0} on:click={() => movePlan(-1)}><ArcIcon name="back" size={22} weight="bold" /></button>
                <div class="plan-strip" bind:this={planStrip} aria-label="Выбор тарифа">
                  {#each productPlans as plan, planIndex}
                    {@const planHasDiscount = hasFirstPurchaseDiscount && (earlyDiscount
                      ? !discountPilotOffer?.claimed_order_id || Number(discountPilotOffer.claimed_tariff_id) === Number(plan.id)
                      : Number(plan.id) === Number(discountPilotOffer?.tariff_id))}
                    {@const planBaseCents = Math.round(Number(plan.price_rub || 0) * 100)}
                    {@const planFinalCents = discountPilotOffer?.claimed_order_id && Number(discountPilotOffer.claimed_tariff_id) === Number(plan.id)
                      ? Number(discountPilotOffer.final_amount_cents)
                      : discountedSubscriptionCents(planBaseCents, discountPilotOffer?.discount_percent)}
                    <button class="plan-card" data-plan-index={planIndex} class:active={selectedPlanId === plan.id} aria-pressed={selectedPlanId === plan.id} on:click={() => choosePlan(plan.id)}>
                      <span class="plan-term">{planPeriod(plan)}</span>
                      <em class="plan-badge" class:empty={!planHasDiscount && !planBadge(plan)} aria-hidden={!planHasDiscount && !planBadge(plan)}>{planHasDiscount ? `−${discountPilotOffer.discount_percent}%` : (planBadge(plan) || " ")}</em>
                      <strong><span class="plan-money">{planHasDiscount ? rubFromCents(planFinalCents) : rub(planMonthly(plan))}</span><b>{planHasDiscount ? 'всего' : '/ мес'}</b></strong>
                      {#if planHasDiscount}
                        <small>Вместо <del class="plan-money">{rubFromCents(planBaseCents)}</del></small>
                      {:else}
                        <small>Всего <span class="plan-money">{rub(plan.price_rub)}</span></small>
                      {/if}
                      {#if selectedPlanId === plan.id}<i><ArcIcon name="check" size={15} weight="bold" /></i>{/if}
                    </button>
                  {/each}
                </div>
                <button class="plan-arrow next" aria-label="Следующий период" disabled={productPlans.findIndex((plan) => plan.id === selectedPlanId) >= productPlans.length - 1} on:click={() => movePlan(1)}><ArcIcon name="arrow" size={22} weight="bold" /></button>
              </div>
            {:else}
              <p class="purchase-empty">Тарифы загружаются…</p>
            {/if}

            <section class="purchase-config plan-summary" aria-live="polite">
              <div class="config-copy">{#key selectedPlanId}<dl class="plan-composition" in:fly={{y:reducedMotion?0:5,duration:reducedMotion?0:180}}>{#each productDescription(selectedPlan) as row}<div><dt>{row[0]}</dt><dd>{row[1]}</dd></div>{/each}</dl>{/key}</div>
            </section>

            <nav class="purchase-utilities" aria-label="Другие варианты">
            <button class="custom-tariff-open" on:click={openCustomTariff}><ArcIcon name="settings" size={18} weight="duotone" /><span>Создать свой тариф</span><ArcIcon name="arrow" size={17} weight="bold" /></button>
            {#if primary?.is_active}<button class="custom-tariff-open" on:click={() => { addonsOpen=true; window.scrollTo({top:0,behavior:'instant'}) }}><ArcIcon name="wallet" size={18} weight="duotone" /><span>Докупить трафик или устройства</span><ArcIcon name="arrow" size={17} weight="bold" /></button>{/if}
            </nav>
          {/if}

          {#if !preExpiryLoading && !preExpiryBlocked}
            <section class="purchase-total">
            {#if discountAppliesToSelection}
              <p class="discount-offer-note" data-testid="first-purchase-discount-note">
                {#if earlyDiscount}Скидка {discountPilotOffer.discount_percent}% на первую покупку до {discountPilotOffer.expires_at_msk}. Оставшиеся дни триала сохранятся.{:else}Скидка {discountPilotOffer.discount_percent}% (вместо {rubFromCents(discountBaseCents)}) действует до {discountPilotOffer.expires_at_msk}.{/if} Не суммируется с промокодами.
              </p>
            {/if}
            {#if paymentState !== 'idle'}
              <div class="payment-state" class:success={paymentState === 'success'} class:canceled={paymentState === 'canceled'} class:review={paymentState === 'review'} role="status" aria-live="polite">
                <span class="payment-state-icon">
                  {#if paymentState === 'success'}<ArcIcon name="check" size={19} weight="bold" />
                  {:else if paymentState === 'canceled'}<b aria-hidden="true">×</b>
                  {:else if paymentState === 'review'}<ArcIcon name="headset" size={19} weight="bold" />
                  {:else}<i class="payment-spinner"></i>{/if}
                </span>
                <div>
                  <strong>{paymentState === 'success' ? 'Оплата получена' : paymentState === 'canceled' ? 'Платёж отменён' : paymentState === 'review' ? 'Оплата на проверке' : 'Ожидаем оплату'}</strong>
                  <p>{paymentMessage}</p>
                </div>
              </div>
            {/if}
            <button disabled={!selectedPlan || paymentBusy || paymentChecking} on:click={purchaseAction}>
              <span>{paymentBusy || paymentChecking ? 'Подождите…' : paymentState === 'success' ? 'Вернуться в ArcVPN' : paymentState === 'review' ? 'Написать в поддержку' : paymentState === 'awaiting' ? 'Открыть СБП снова' : paymentState === 'canceled' ? 'Создать новый платёж' : 'Выбрать способ оплаты'}</span>
              {#if paymentState === 'idle' || paymentState === 'canceled'}<strong>{rubFromCents(purchaseTotalCents)}</strong>{/if}
            </button>
            {#if paymentOrderId && paymentState === 'awaiting'}<button class="payment-check" disabled={paymentChecking} on:click={() => checkPayment(false)}>Проверить сейчас</button>{/if}
            {#if paymentState === 'idle' && paymentMessage}<p class="purchase-error" role="alert">{paymentMessage}</p>{/if}
          </section>
          {/if}

          {#if paymentMethodOpen}
            <div class="payment-method-backdrop" role="button" tabindex="0" aria-label="Закрыть выбор способа оплаты" on:click={closePaymentBackdrop} on:keydown={paymentBackdropKey} transition:fade={{duration: reducedMotion ? 0 : 140}}>
              <section class="payment-method-sheet" role="dialog" aria-modal="true" aria-labelledby="payment-method-title" use:dialogFocus={() => paymentMethodOpen=false} transition:fly={{y:28,duration: reducedMotion ? 0 : 220,easing:cubicOut}}>
                <header><h2 id="payment-method-title">Способ оплаты</h2><button aria-label="Закрыть" on:click={() => paymentMethodOpen=false}>×</button></header>
                <div class="payment-options">
                  <button class:active={selectedPaymentMethod==='sbp'} on:click={() => selectedPaymentMethod='sbp'}><i><img class="pay-symbol sbp" src={`${import.meta.env.BASE_URL}assets/payments/sbp.svg`} alt="" /></i><span><b>СБП</b><small>Через приложение вашего банка</small></span><em>{#if selectedPaymentMethod==='sbp'}<ArcIcon name="check" size={15} weight="bold" />{/if}</em></button>
                  <button class:active={selectedPaymentMethod==='card'} on:click={() => { selectedPaymentMethod='card'; autoRenew=true }}><i><svg class="pay-symbol card" viewBox="0 0 32 32" aria-hidden="true"><rect x="4" y="7" width="24" height="18" rx="5"/><path d="M4 13h24M9 20h7"/></svg></i><span><b>Картой</b><small>Мир, Visa и Mastercard · можно сохранить</small></span><em>{#if selectedPaymentMethod==='card'}<ArcIcon name="check" size={15} weight="bold" />{/if}</em></button>
                </div>
                <div class="promo-field"><ArcIcon name="gift" size={20}/><input aria-label="Промокод" bind:value={promoCode} on:input={editPromo} maxlength="32" placeholder="Промокод" autocomplete="off"/><button disabled={promoBusy || !promoCode.trim()} on:click={applyPromocode}>{promoBusy ? 'Проверяем…' : 'Применить'}</button></div>
                {#if promoMessage}<p class:success={Boolean(promoQuote)} class="promo-message" role={promoQuote ? 'status' : 'alert'}>{promoMessage}</p>{/if}
                <button class="autorenew" aria-pressed={autoRenew} on:click={() => autoRenew=!autoRenew}><i class:checked={autoRenew}>{#if autoRenew}<ArcIcon name="check" size={15} weight="bold" />{/if}</i><span><b>Автопродление</b><small>{autoRenew ? (selectedPaymentMethod==='sbp' ? 'Счёт СБП сохранится, отключить можно в настройках' : 'Карта сохранится, отключить можно в настройках') : 'Способ оплаты не будет сохранён'}</small></span></button>
                <button class="method-confirm" disabled={paymentBusy || promoBusy} on:click={confirmPaymentMethod}>Оплатить {selectedPaymentMethod==='sbp'?'через СБП':'картой'} · {rubFromCents(purchaseTotalCents)}</button>
                <p>Оплачивая, вы принимаете <a href="/legal/user-agreement" target="_blank">Пользовательское соглашение</a></p>
              </section>
            </div>
          {/if}
        </section>
      {:else if connectOpen}
        <section class="screen connect-page" aria-label="Подключение VPN">
          <header class="connect-page-head">
            <button class="system-back" class:telegram-mobile-hidden={isTelegramWebApp} aria-label="Назад" on:click={handleNativeBack}><ArcIcon name="back" size={20} weight="bold" /></button>
            <div>
              <h1>{connectStage === 'device' ? 'Выберите устройство' : connectStage === 'app' ? 'Какое приложение?' : 'Добавьте ArcVPN'}</h1>
              <p>{connectStage === 'device' ? 'Ссылка уже готова — осталось выбрать платформу.' : connectStage === 'app' ? 'Выберите приложение, которое подходит под ваши задачи.' : `Завершите настройку в ${currentConnectApp.label}.`}</p>
            </div>
          </header>

          {#if subKey}
            <button class="connect-sub-link" on:click={() => copyText(subKey.sub_url, 'Ссылка подписки скопирована')}>
              <span>{subKey.sub_url}</span><ArcIcon name="copy" size={20} weight="bold" />
            </button>
            {#if subKey.reserve_sub_url}
              <div class="connect-reserve">
                <span>Основная ссылка не открывается?</span>
                <button on:click={() => copyText(subKey.reserve_sub_url, 'Резервная ссылка скопирована')}>
                  <ArcIcon name="copy" size={16} weight="bold" /> Скопировать ссылку через CDN
                </button>
                {#if subKey.alternate_sub_url}
                  <button on:click={() => copyText(subKey.alternate_sub_url, 'Ссылка скопирована')}>
                    <ArcIcon name="copy" size={16} weight="bold" /> Скопировать ссылку через arccnet.space
                  </button>
                {/if}
                <small>Для Happ и INCY. Все ссылки ведут к одной подписке. Домен arccnet.space использует тот же сервер, что и основная ссылка.</small>
              </div>
            {/if}
          {/if}

          {#if connectStage === 'device'}
            {#if !subKey}
              <div class="empty-connect"><ArcIcon name="lock" size={28} /><h3>Нет активной подписки</h3><p>Оформите тариф, и здесь появится персональная ссылка для подключения.</p></div>
              <button class="connect-main-action" on:click={buy}>Оформить подписку</button>
            {:else}
              <h2 class="connect-section-title">Устройства</h2>
              <div class="connect-device-grid">
                {#each devicesList as item}
                  <button on:click={() => chooseDevice(item.id)}>
                    <i>{#if item.id === 'linux'}<img class="linux-device-icon" src={`${asset}/linux-tux.svg`} alt="" />{:else}<DeviceIcon name={item.icon} size={27} />{/if}</i>
                    <span><b>{item.label}</b><small>{item.hint}</small></span>
                    <ArcIcon name="caret" size={18} weight="bold" />
                  </button>
                {/each}
              </div>
            {/if}
          {:else if connectStage === 'app'}
            <div class="connect-app-grid" aria-label="Выбор приложения">
              {#each Object.entries(appCatalog) as [appId, app]}
                <button class:active={selectedConnectApp === appId} on:click={() => chooseConnectApp(appId)}>
                  <span>{app.label}</span>
                  <img src={app.art} alt={`Приложение ${app.label}`} />
                  <em>Поддерживается</em>
                </button>
              {/each}
            </div>
            <button class="connect-main-action" on:click={installConnectApp}><ArcIcon name="download" size={20} weight="bold" />Установить {currentConnectApp.label}</button>
            <button class="connect-secondary-action" on:click={importSelectedApp}>Импортировать в {currentConnectApp.label}</button>
          {:else}
            <article class="connect-finish-card">
              <img src={currentConnectApp.art} alt="" />
              <div><span>Последний шаг</span><h2>Откройте {currentConnectApp.label}</h2><p>{selectedConnectApp === 'happ' ? 'Нажмите кнопку ниже — ArcVPN передаст подписку в Happ.' : 'Ссылка уже скопирована. В INCY выберите добавление подписки из буфера обмена.'}</p></div>
            </article>
            {#if selectedConnectApp === 'happ'}
              <button class="connect-main-action" on:click={importToHapp}>Импортировать в Happ</button>
            {:else}
              <button class="connect-main-action" on:click={() => copyText(subKey.sub_url, 'Ссылка подписки скопирована')}><ArcIcon name="copy" size={19} weight="bold" />Скопировать ссылку ещё раз</button>
            {/if}
            <p class="connect-safety"><ArcIcon name="check" size={18} weight="bold" />Персональная ссылка не публикуется и остаётся только у вас.</p>
          {/if}
        </section>
      {:else if $status.loading || (!$status.loaded && !$status.error)}
        <section class="screen session-loading" aria-label="Проверяем вход" aria-live="polite">
          <div class="brand"><img src={`${import.meta.env.BASE_URL}assets/arc-flow/arc-logo.svg`} alt="" /><span>ArcVPN</span></div>
          <i aria-hidden="true"></i><p>Проверяем вход…</p>
        </section>
      {:else if $status.error === 'unauthorized'}
        <section class="screen login-screen" aria-label="Вход в ArcVPN">
          <div class="login-inner">
            <div class="login-brand"><div class="login-mark"><img src={`${import.meta.env.BASE_URL}assets/arc-flow/arc-logo.svg`} alt="" /></div><span>ArcVPN</span></div>
            <div class="login-copy"><h1>Добро пожаловать<br />в ArcVPN</h1><span>Войдите по email или через Telegram. Если аккаунта ещё нет, мы создадим его после подтверждения — пароль не нужен.</span></div>
            <section class="email-form login-form">
              <label><span>Email</span><input type="email" autocomplete="email" bind:value={emailInput} placeholder="name@example.com" disabled={emailBusy || emailStep === 'code'} /></label>
              {#if emailStep === 'code'}<label><span>Код из письма</span><input inputmode="numeric" maxlength="6" autocomplete="one-time-code" bind:value={emailCode} placeholder="000000" /></label>{/if}
              {#if emailStep === 'email'}<button disabled={emailBusy || !emailInput.includes('@')} on:click={() => sendEmailCode('auto')}>Продолжить по email</button>{:else}<button disabled={emailBusy || emailCode.length !== 6} on:click={() => confirmEmailCode('auto')}>Подтвердить и продолжить</button>{/if}
            </section>
            {#if emailMessage}<p class="form-message" role="status">{emailMessage}</p>{/if}
            {#if emailStep === 'code'}<button class="login-change-email" disabled={emailBusy} on:click={changeLoginEmail}>Изменить email</button>{/if}
            {#if !isTelegramWebApp}
              <div class="login-divider"><span>или</span></div>
              {#if botLoginUrl}
                <button class="telegram-login" on:click={() => openTelegram(botLoginUrl)}><ArcIcon name="telegram" size={19} weight="fill" />Войти через Telegram</button>
              {:else}
                <p class="telegram-login-state" role="status">Подключаем Telegram…</p>
              {/if}
            {/if}
            <p class="login-help">Новому аккаунту — 1 день бесплатно. По желанию — ещё 7 дней Standard за 10 ₽. Если аккаунт уже есть, вы просто войдёте в него.</p>
          </div>
        </section>
      {:else if active === 'home'}
        <section class="screen home-screen" aria-label="Главная">
          <div class="brand">
            <img src={`${import.meta.env.BASE_URL}assets/arc-flow/arc-logo.svg`} alt="" />
            <span>ArcVPN</span>
          </div>

          <p class="eyebrow">{primary?.is_active ? 'Осталось' : 'Подписка'}</p>
          <div class="days"><strong>{primary?.is_active ? remainingDays : '—'}</strong>{#if primary?.is_active}<span>{daysWord(remainingDays)}</span>{/if}</div>
          <p class="expires">
            {#if $status.loading && !$status.data}загружаем данные…
            {:else if primary?.is_active}до {formatDate(primary.expires_at_unix)}
            {:else if primary}закончилась {formatDate(primary.expires_at_unix)}
            {:else}оформите подписку, чтобы подключиться{/if}
          </p>

          <div class="stats">
            <button class="stat" on:click={openDevices}>
              <ArcIcon name="devices" size={18} weight="duotone" />
              <span><b>{registeredDevices.length} из {deviceLimit}</b><small>устройств подключено</small></span>
            </button>
            <button class="stat">
              <ArcIcon name="signal" size={18} weight="duotone" />
              <span><b>{lteValue}</b><small>LTE-трафика осталось</small></span>
            </button>
          </div>

          {#if freeTrialBusy}<p class="form-message" role="status">Активируем ваш бесплатный день…</p>{/if}
          {#if freeTrialMessage}<p class="form-message" role="alert">{freeTrialMessage}</p><button class="login-change-email" on:click={activateFreeTrial}>Получить бесплатный день</button>{/if}
          <div class="actions">
            <button class="primary" on:click={openPurchase}><ArcIcon name="wallet" size={20} weight="duotone" />{primary?.is_active ? 'Продлить подписку' : 'Оформить подписку'}</button>
            <button class="secondary" on:click={openConnect}><ArcIcon name="download" size={20} weight="bold" />Подключить VPN</button>
          </div>

          {#if preExpiryUnavailableMessage}
            <p class="form-message" role="alert" data-testid="trial-pre-expiry-unavailable">{preExpiryUnavailableMessage}</p>
          {/if}
          {#if homeOfferActive && homeOfferButtonText}
            <div class="trial-pre-expiry-offer" data-testid="trial-pre-expiry-offer">
              <button class="trial-pre-expiry-btn" type="button" on:click={openPreExpiryOffer}>
                <span>{homeOfferButtonText}</span>
                <i><ArcIcon name="arrow" size={18} weight="bold" /></i>
              </button>
              <p class="trial-pre-expiry-note">{homeOfferSubtext}</p>
            </div>
          {/if}

          {#if account?.identity_source === 'email' && (['available','pending','created','canceled','failed'].includes(account?.paid_trial_offer) || paymentKind === 'trial' && paymentOrderId) && paidTrialDismissed}
            <button class="paid-trial-banner" on:click={reopenPaidTrial}>
              <span><small>ПРОБНЫЙ ПЕРИОД</small><b>Ещё 7 дней Standard за 10 ₽</b><em>5 ГБ обхода глушилок · автопродление</em></span>
              <i><ArcIcon name="arrow" size={18} weight="bold" /></i>
            </button>
          {/if}

          <div class="shortcuts">
            <button class="shortcut" on:click={() => selectTab('friends')}>
              <span class="shortcut-copy">
                <b>Пригласи друга</b>
                <i><ArcIcon name="arrow" size={17} weight="bold" /></i>
              </span>
              <img src={`${asset}/referral-gift-v2.png`} alt="" />
            </button>
            <button class="shortcut" on:click={() => selectTab('support')}>
              <span class="shortcut-copy">
                <b>Поддержка</b>
                <i><ArcIcon name="arrow" size={17} weight="bold" /></i>
              </span>
              <img src={`${asset}/support-agent-v2.png`} alt="" />
            </button>
          </div>
        </section>

      {:else if active === 'friends'}
        <section class="screen inner-screen referral-screen" aria-label="Друзья">
          <article class="referral-hero">
            <div class="referral-art"><img class="referral-gift-art" src={`${asset}/referral-gift-phone-v4.png`} alt="" /></div>
            <div class="referral-copy">
              <h1>Приглашайте друзей</h1>
              <p>{#if referralEntryBonus > 0}+{referralEntryBonus} {daysWord(referralEntryBonus)} вам после первого подключения друга.{/if}
              {#if referralBonus > 0} После первой оплаты получите по {referralBonus} {daysWord(referralBonus)}.{/if}</p>
            </div>
          </article>

          <div class="metric-grid">
            <article in:fly={{y:reducedMotion?0:10,delay:reducedMotion?0:70,duration:reducedMotion?0:260}}><span>Приглашено</span><strong>{ref.total_invited ?? 0}</strong><small>друзей</small></article>
            <article in:fly={{y:reducedMotion?0:10,delay:reducedMotion?0:120,duration:reducedMotion?0:260}}><span>Получено</span><strong>{ref.earned_days ?? 0}</strong><small>дней</small></article>
          </div>
          <section class="content-block">
            <div class="block-title"><div><span>Ваша ссылка</span><small>Скопируйте её и отправьте другу</small></div><ArcIcon name="link" size={21} weight="duotone" /></div>
            <div class="link-switch" class:telegram={referralLinkType === 'telegram'} aria-label="Вид реферальной ссылки">
              <button class:active={referralLinkType === 'site'} aria-pressed={referralLinkType === 'site'} on:click={() => (referralLinkType = 'site')}>Для сайта</button>
              <button class:active={referralLinkType === 'telegram'} aria-pressed={referralLinkType === 'telegram'} on:click={() => (referralLinkType = 'telegram')}>Для Telegram</button>
            </div>
            <button class="referral-link" disabled={!currentReferralLink} on:click={() => copyText(currentReferralLink, 'Реферальная ссылка скопирована')}><span>{currentReferralLink || 'Ссылка загружается…'}</span><i><ArcIcon name="copy" size={19} weight="bold" /></i></button>
            <button class="qr-referral invite-referral" disabled={!currentReferralLink} on:click={shareReferral}>Пригласить друга</button>
            <button class="qr-referral" disabled={!currentReferralLink} on:click={openReferralQr}><ArcIcon name="qr" size={19} weight="bold" />Показать QR-код</button>
          </section>
        </section>

      {:else if active === 'support'}
        <section class="screen inner-screen" class:chat-screen={supportChatOpen} class:support-screen={!supportChatOpen} aria-label="Поддержка">
          {#if supportChatOpen}
            <header class="chat-toolbar">
              <button class="system-back" class:telegram-mobile-hidden={isTelegramWebApp} aria-label="Назад" on:click={closeSupportChat}><ArcIcon name="back" size={20} weight="bold" /></button>
              <div><h1>Поддержка ArcVPN</h1><p>{supportAiHandoff ? 'Диалог у поддержки · ИИ приостановлен' : supportAiEnabled ? 'ИИ помогает сразу · менеджер тоже видит диалог' : 'Менеджер ответит в этом чате'}</p></div>
            </header>
            <section class="support-chat" bind:this={supportHistory} role="log" aria-label="История диалога" aria-live="polite" aria-relevant="additions text">
              {#if supportLoading && !supportMessages.length}<p class="chat-placeholder" role="status">Загружаем диалог…</p>
              {:else if !supportMessages.length && !supportError}<div class="chat-empty"><ArcIcon name="chat" size={28} weight="duotone" /><h2>Чем можем помочь?</h2><p>Опишите вопрос или выберите тему ниже.<br />Ответ появится здесь.</p></div>{/if}
              {#each supportTimeline as message (message.id)}
                {#if message.showDay}<div class="chat-day"><span>{message.dayLabel}</span></div>{/if}
                <div class:mine={message.sender === 'user'} class:incoming={message.sender !== 'user'} class="chat-row" in:fly={{ y: reducedMotion ? 0 : 6, duration: reducedMotion ? 0 : 180 }}>
                  <article class:mine={message.sender === 'user'} class="chat-message">
                    {#if message.sender !== 'user'}<b>{message.is_ai ? 'ИИ-помощник ArcVPN' : 'Поддержка ArcVPN'}</b>{/if}
                    <p>{message.body}</p>
                    {#if message.guideUrl}
                      <a class="chat-guide" href={message.guideUrl} target="_blank" rel="noopener noreferrer">{supportGuideLinks.get(message.guideUrl)}</a>
                    {/if}
                    <small>{chatTime(message.created_at)}</small>
                  </article>
                </div>
                {#if message.is_ai && message.id === supportManagerMessageId}
                  <div class="chat-manager">
                    {#if supportManagerRequested}
                      <span role="status"><ArcIcon name="check" size={16} />Менеджер приглашён</span>
                    {:else}
                      <button type="button" disabled={supportManagerBusy || supportBusy} on:click={() => inviteSupportManager(message.id)}>
                        <ArcIcon name="headset" size={17} />{supportManagerBusy ? 'Отправляем запрос…' : 'Позвать менеджера'}
                      </button>
                      {#if supportManagerError}<p role="alert">{supportManagerError}</p>{/if}
                    {/if}
                  </div>
                {/if}
              {/each}
              {#if supportError}<div class="chat-error" role="alert"><p>{supportError}</p><button disabled={supportBusy} on:click={() => supportSendFailed ? submitSupportMessage() : loadSupportMessages()}>Повторить</button></div>{/if}
              {#if supportAiPending}<div class="chat-typing" role="status" aria-live="polite"><span aria-hidden="true"><i></i><i></i><i></i></span>ИИ готовит ответ</div>{/if}
            </section>
            <div class="chat-input-zone">
              <button class="chat-topic-trigger" bind:this={supportTopicTrigger} aria-haspopup="dialog" aria-expanded={supportTopicOpen} aria-controls="support-topics" disabled={supportBusy} on:click={openSupportTopics}><ArcIcon name="chat" size={17} />{supportInput.trim() ? 'Добавить шаблон' : 'Выбрать тему'}<ArcIcon name="caret" size={14} /></button>
              <form class="chat-compose" on:submit|preventDefault={submitSupportMessage}>
                <textarea rows="1" maxlength="2000" bind:this={supportComposer} bind:value={supportInput} use:composerSize={supportInput} placeholder="Напишите сообщение…" aria-label="Сообщение поддержке"></textarea>
                <button aria-label="Отправить" disabled={supportBusy || !supportInput.trim()}><ArcIcon name="send" size={19} weight="bold" /></button>
              </form>
            </div>
            {#if supportTopicOpen}
              <div class="support-topic-backdrop" role="button" tabindex="0" aria-label="Закрыть выбор темы" on:click={() => supportTopicOpen = false} on:keydown={(event) => { if (event.key === 'Escape' || event.key === 'Enter') supportTopicOpen = false }} transition:fade={{duration:reducedMotion?0:140}}></div>
              <section id="support-topics" class="support-topic-panel" style:width={`${supportTopicPlacement.width}px`} style:left={`${supportTopicPlacement.left}px`} style:bottom={`${supportTopicPlacement.bottom}px`} style:max-height={`${supportTopicPlacement.maxHeight}px`} role="dialog" aria-modal="true" aria-labelledby="support-topics-title" use:dialogFocus={() => supportTopicOpen=false} transition:topicExpand={{duration:reducedMotion?0:280}}>
                <header><div><h2 id="support-topics-title">С чем помочь?</h2><p>Готовое сообщение появится в поле ввода.</p></div><button aria-label="Закрыть выбор темы" on:click={() => supportTopicOpen=false}><ArcIcon name="close" size={19}/></button></header>
                <div class="support-topic-list">{#each supportTopics as topic}<button on:click={() => chooseSupportTopic(topic)}><span><b>{topic.title}</b><small>{topic.hint}</small></span><ArcIcon name="arrow" size={17}/></button>{/each}</div>
              </section>
            {/if}
          {:else}
            <header class="section-head"><h1>Поддержка</h1></header>

            <article class="support-hero">
              <div><span>Живой чат</span><h2>Мы рядом</h2><p>Напишите менеджеру — история обращения сохранится.</p><button on:click={openSupport}><ArcIcon name="chat" size={19} weight="duotone" />Перейти в чат</button></div>
              <img src={`${asset}/support-agent-v2.png`} alt="" />
            </article>

            <section class="faq-section">
              <div class="section-label"><span>Частые вопросы</span><small>{faqs.length} ответа</small></div>
              {#each faqs as faq, i}
                <button class="faq" class:open={openFaq === i} aria-expanded={openFaq === i} aria-controls={`support-answer-${i}`} on:click={() => toggleFaq(i)}>
                  <span class="faq-number">{i + 1}</span>
                  <span class="faq-copy"><b>{faq[0]}</b>{#if openFaq === i}<small id={`support-answer-${i}`} transition:slide={{duration: reducedMotion ? 0 : 200}}>{faq[1]}</small>{/if}</span>
                  <i><ArcIcon name="caret" size={18} weight="bold" /></i>
                </button>
              {/each}
            </section>
          {/if}
        </section>

      {:else}
        <section class="screen inner-screen settings-screen" aria-label="Настройки">
          <header class="section-head subpage-head" class:native-back-head={settingsPage !== 'main'}>
            <div><h1>{settingsPage === 'main' ? 'Настройки' : settingsPage === 'devices' ? 'Устройства' : settingsPage === 'notifications' ? 'Уведомления' : settingsPage === 'email' ? 'Email' : settingsPage === 'billing' ? 'Автопродление' : 'Соглашение'}</h1></div>
          </header>

          {#if settingsError}<p class="settings-error">{settingsError}</p>{/if}

          {#if settingsPage === 'main'}
            <article class="profile-card">
              {#if user?.photo_url}<img class="avatar avatar-photo" src={user.photo_url} alt="" />{:else}<div class="avatar">{displayName.charAt(0).toUpperCase()}</div>{/if}
              <div><strong>{displayName}</strong><span>{telegramId ? `Telegram ID · ${telegramId}` : username}</span></div>
            </article>

            <section class="settings-group">
              <h2>Подписка</h2>
              <button class="setting-row" on:click={() => openSettingsPage('devices')}><i><ArcIcon name="devices" size={21} weight="duotone" /></i><span><b>Устройства</b><small>{registeredDevices.length} из {deviceLimit} подключено</small></span><ArcIcon name="caret" size={17} weight="bold" /></button>
              {#if isTelegramWebApp}<button class="setting-row" on:click={() => openSettingsPage('notifications')}><i><ArcIcon name="bell" size={21} weight="duotone" /></i><span><b>Уведомления</b><small>Срок, трафик и новые подключения</small></span><ArcIcon name="caret" size={17} weight="bold" /></button>{/if}
              <button class="setting-row" on:click={() => openSettingsPage('billing')}><i><ArcIcon name="wallet" size={21} weight="duotone" /></i><span><b>Автопродление</b><small>{recurring.enabled ? (recurring.method?.display_title || 'Способ оплаты привязан') : recurring.provider_ready ? 'Не подключено' : 'Ожидает согласования YooKassa'}</small></span>{#if recurring.enabled}<em class="connected"><ArcIcon name="check" size={17} weight="bold" /></em>{:else}<ArcIcon name="caret" size={17} weight="bold" />{/if}</button>
            </section>

            <section class="settings-group">
              <h2>Способы входа</h2>
              <button class="setting-row login-row" on:click={() => openSettingsPage('email')}><i><ArcIcon name="email" size={21} weight="duotone" /></i><span><b>Email</b><small>{account?.email || 'Вход без отдельной регистрации'}</small></span>{#if account?.email_verified}<em class="connected"><ArcIcon name="check" size={17} weight="bold" /></em>{:else}<ArcIcon name="caret" size={17} weight="bold" />{/if}</button>
              <button class="setting-row login-row" disabled={account?.identity_source === 'email'}><i class="telegram"><ArcIcon name="telegram" size={21} weight="fill" /></i><span><b>Telegram</b><small>{account?.identity_source === 'email' ? 'Не подключён' : username}</small></span>{#if account?.identity_source !== 'email'}<em class="connected"><ArcIcon name="check" size={17} weight="bold" /></em>{/if}</button>
              {#if !isTelegramWebApp}<button class="setting-row login-row logout-row" on:click={() => logoutConfirmOpen = true}><i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 5H6.8A1.8 1.8 0 0 0 5 6.8v10.4A1.8 1.8 0 0 0 6.8 19H10M14.5 8.5 18 12l-3.5 3.5M9 12h9"/></svg></i><span><b>Выйти из аккаунта</b><small>Завершить сеанс в этом браузере</small></span><ArcIcon name="caret" size={17} weight="bold" /></button>{/if}
            </section>

            <section class="settings-group">
              <h2>Информация</h2>
              <button class="setting-row" on:click={() => openSettingsPage('agreement')}><i><ArcIcon name="file" size={21} weight="duotone" /></i><span><b>Соглашение и конфиденциальность</b><small>Редакция от 10 сентября 2026</small></span><ArcIcon name="caret" size={17} weight="bold" /></button>
            </section>
          {:else if settingsPage === 'devices'}
            <p class="subpage-intro">Чтобы заново подключить INCY или Happ, выберите «Ссылки» у своего устройства. Дополнительное место не понадобится.</p>
            <div class="device-summary"><strong>{registeredDevices.length}</strong><span>подключено</span><small>из {deviceLimit} доступных слотов</small></div>
            <section class="device-list">
              {#if registeredDevices.length}
                {#each registeredDevices as device}
                  <article class="registered-device">
                    <i>{#if device.browser === 'incy'}<IncyIcon />{:else}<DeviceIcon name={deviceIcon(device.platform)} size={25} />{/if}</i>
                    <span>
                      {#if editingDeviceId === device.id}
                        <input class="device-name-input" maxlength="60" bind:value={deviceNameDraft} on:keydown={(event) => event.key === 'Enter' && saveDeviceName(device.id)} />
                      {:else}
                        <b>{device.platform === 'unknown' ? (device.browser === 'incy' ? 'Устройство INCY' : device.browser === 'happ' ? 'Устройство Happ' : 'Приложение не определено') : (device.display_name || device.model || 'Устройство')}</b>
                      {/if}
                      <small>{[device.model && device.model !== device.display_name ? device.model : '', device.screen_size, device.browser].filter(Boolean).join(' · ') || 'Данные платформы скрыты системой'}</small>
                    </span>
                    <div class="device-actions">
                      {#if editingDeviceId === device.id}
                        <button disabled={deviceActionBusy || deviceNameDraft.trim().length < 2} on:click={() => saveDeviceName(device.id)}>Сохранить</button>
                        <button on:click={() => editingDeviceId = null}>Отмена</button>
                      {:else}
                        <button class="link-toggle" aria-expanded={linkDevice?.id === device.id} disabled={deviceActionBusy} on:click={() => toggleDeviceLinks(device.id)}>Ссылки</button>
                        <button on:click={() => startDeviceRename(device)}>Название</button>
                        <button class:confirm={releaseConfirmId === device.id} disabled={deviceActionBusy} on:click={() => confirmReleaseDevice(device.id)}>{releaseConfirmId === device.id ? 'Подтвердить' : 'Освободить'}</button>
                      {/if}
                    </div>
                    {#if linkDevice?.id === device.id}
                      {#if linkDevice.loading}
                        <p class="link-info" role="status">Получаем ссылки…</p>
                      {:else if linkDevice.error}
                        <p class="link-info link-error" role="alert">Ссылки недоступны. Проверьте подписку и обновите список устройств.</p>
                      {:else}
                        <div class="device-links">
                          <p>Скопируйте ссылку и добавьте её в приложение на этом устройстве. Если основная не загружается, попробуйте резервную.</p>
                          <button on:click={() => copyText(linkDevice.primary, 'Основная ссылка скопирована')}><ArcIcon name="copy" size={16} />Основная</button>
                          <button on:click={() => copyText(linkDevice.reserve, 'Резервная ссылка скопирована')}><ArcIcon name="copy" size={16} />Резервная</button>
                        </div>
                      {/if}
                    {/if}
                  </article>
                {/each}
              {:else if accountLoading}<p class="empty-state">Загружаем устройства…</p>
              {:else}<p class="empty-state">Пока нет импортированных устройств.</p>{/if}
            </section>
            {#if restoreNotice}<p role="status" class="subpage-intro">{restoreNotice}</p>{/if}
            {#if restorableDevices.length}
              <details class="device-list">
                <summary>Отключённые устройства ({restorableDevices.length})</summary>
                {#if registeredDevices.length >= deviceLimit}
                  <p class="subpage-intro">Для восстановления нужно свободное место.</p>
                {/if}
                {#each restorableDevices as device}
                  <article class="registered-device">
                    <i><DeviceIcon name={deviceIcon(device.platform)} size={25} /></i>
                    <span><b>{device.display_name || device.platform || 'Устройство'}</b>
                      <small>Отключено {new Date(device.revoked_at.replace(' ', 'T') + 'Z').toLocaleString('ru-RU')}</small>
                    </span>
                    <div class="device-actions">
                      <button disabled={deviceActionBusy || registeredDevices.length >= deviceLimit} on:click={() => confirmRestoreDevice(device)}>Восстановить</button>
                    </div>
                  </article>
                {/each}
              </details>
            {/if}
            <button class="subpage-primary" on:click={openConnect}><ArcIcon name="download" size={19} weight="bold" />Подключить новое устройство</button>
          {:else if settingsPage === 'notifications'}
            <p class="subpage-intro">Выберите, какие служебные сообщения ArcVPN может отправлять вам в Telegram.</p>
            <section class="preference-list">
              <button on:click={() => togglePreference('expiry')}><span><b>Срок подписки</b><small>Напомним до окончания и после отключения</small></span><i class:on={preferences.expiry}><em></em></i></button>
              <button on:click={() => togglePreference('traffic')}><span><b>Остаток трафика</b><small>Предупредим при достижении порогов</small></span><i class:on={preferences.traffic}><em></em></i></button>
              <button on:click={() => togglePreference('connection')}><span><b>Новое подключение</b><small>Сообщим о первом подключении ключа</small></span><i class:on={preferences.connection}><em></em></i></button>
            </section>
          {:else if settingsPage === 'email'}
            <p class="subpage-intro">Email — дополнительный способ войти в тот же аккаунт ArcVPN вне Telegram. Новая регистрация не создаётся.</p>
            {#if account?.email_verified}
              <section class="email-connected"><i><ArcIcon name="email" size={25} weight="duotone" /></i><span><small>Подтверждённый email</small><b>{account.email}</b></span><em><ArcIcon name="check" size={17} /></em></section>
              <button class="danger-action" disabled={emailBusy} on:click={removeEmail}>Отвязать email</button>
            {:else}
              <section class="email-form">
                <label><span>Email</span><input type="email" autocomplete="email" bind:value={emailInput} placeholder="name@example.com" disabled={emailBusy || emailStep === 'code'} /></label>
                {#if emailStep === 'code'}<label><span>Код из письма</span><input inputmode="numeric" maxlength="6" autocomplete="one-time-code" bind:value={emailCode} placeholder="000000" /></label>{/if}
                {#if emailStep === 'email'}<button disabled={emailBusy || !emailInput.includes('@')} on:click={() => sendEmailCode('link')}>Получить код</button>{:else}<button disabled={emailBusy || emailCode.length !== 6} on:click={() => confirmEmailCode('link')}>Подтвердить</button>{/if}
              </section>
            {/if}
            {#if emailMessage}<p class="form-message">{emailMessage}</p>{/if}
          {:else if settingsPage === 'billing'}
            <p class="subpage-intro">Здесь можно самостоятельно управлять сохранённым способом оплаты. После отключения ArcVPN больше не сможет выполнять автоматические списания.</p>
            <section class="recurring-card" class:enabled={recurring.enabled}>
              <i><ArcIcon name="wallet" size={26} weight="duotone" /></i>
              <span><small>{recurring.enabled ? 'Автопродление включено' : 'Автопродление не подключено'}</small><b>{recurring.enabled ? (recurring.method?.display_title || 'Сохранённый способ оплаты') : recurring.provider_ready ? 'Способ оплаты не привязан' : 'Ожидаем подключение опции YooKassa'}</b></span>
              {#if recurring.enabled}<em><ArcIcon name="check" size={17} weight="bold" /></em>{/if}
            </section>
            {#if recurring.enabled}
              <div class="recurring-note"><b>Что произойдёт после отключения</b><p>Сохранённый идентификатор способа оплаты будет удалён из ArcVPN. Текущая подписка продолжит работать до своей даты окончания.</p></div>
              <button class="danger-action" class:confirm={recurringConfirm} disabled={recurringBusy} on:click={removeRecurring}>{recurringBusy ? 'Отключаем…' : recurringConfirm ? 'Подтвердить отключение' : 'Отключить и отвязать способ оплаты'}</button>
            {:else}
              <div class="recurring-note"><b>Как подключить</b><p>После согласования с YooKassa включите галочку «Автопродление» при оплате. Привязанный способ появится здесь автоматически.</p></div>
            {/if}
          {:else}
            <article class="agreement">
              <div class="agreement-meta"><span>Документы ArcVPN</span><small>Редакция от 10 сентября 2026</small></div>
              <h2>Соглашение и конфиденциальность</h2>
              <p>Полная актуальная версия содержит условия подписки, оплаты и автопродления, правила возвратов и использования сервиса, а также состав обрабатываемых данных, сроки хранения и права пользователя.</p>
              <a class="agreement-link" href="/legal/user-agreement" target="_blank" rel="noopener"><ArcIcon name="file" size={18} weight="duotone" />Открыть полный документ</a>
              <button on:click={openSupport}><ArcIcon name="chat" size={18} weight="duotone" />Задать вопрос поддержке</button>
            </article>
          {/if}
        </section>
      {/if}
    </main>
  {/key}

  {#if account?.identity_source === 'email' && !freeTrialBusy && !freeTrialMessage && ((['available','pending','created','canceled','failed'].includes(account?.paid_trial_offer) && !paymentOrderId) || paymentKind === 'trial' && paymentOrderId) && !paidTrialDismissed}
    <div class="paid-trial-backdrop" transition:fade={{duration: reducedMotion ? 0 : 160}}>
      <section class="paid-trial-card" role="dialog" aria-modal="true" aria-labelledby="paid-trial-title" use:dialogFocus={dismissPaidTrial} transition:fly={{y:24,duration: reducedMotion ? 0 : 220,easing:cubicOut}}>
        {#if paymentKind === 'trial' && paymentOrderId && paymentState !== 'canceled'}
        <span class="paid-trial-kicker">ПРОБНЫЙ STANDARD · 10 ₽</span>
        <h2 id="paid-trial-title">{paymentState === 'success' ? 'Всё готово к подключению' : paymentState === 'review' ? 'Оплата на проверке' : 'Завершите оплату'}</h2>
        <p role="status" aria-live="polite">{paymentMessage}</p>
        {#if paymentState === 'success'}
          <button class="paid-trial-pay" on:click={() => finishTrialPayment(true)}>Подключить VPN</button>
          <button class="paid-trial-later" on:click={() => finishTrialPayment()}>Вернуться в кабинет</button>
        {:else if paymentState === 'review'}
          <button class="paid-trial-pay" on:click={() => { dismissPaidTrial(); selectTab('support'); openSupport() }}>Написать в поддержку</button>
          <button class="paid-trial-later" on:click={dismissPaidTrial}>Вернуться в кабинет</button>
        {:else}
          <button class="paid-trial-pay" disabled={!paymentConfirmationUrl} on:click={reopenPayment}>Открыть оплату снова · 10 ₽</button>
          <button class="paid-trial-later" disabled={paymentChecking} on:click={() => checkPayment(false)}>{paymentChecking ? 'Проверяем…' : 'Я оплатил — проверить'}</button>
          <button class="login-change-email" on:click={dismissPaidTrial}>Вернуться в кабинет</button>
        {/if}
        {:else}
        <span class="paid-trial-kicker">ПРЕДЛОЖЕНИЕ ДЛЯ НОВОГО АККАУНТА</span>
        <h2 id="paid-trial-title">Попробуйте ArcVPN за 10 ₽</h2>
        {#if paymentState === 'canceled'}<p class="paid-trial-error" role="status">Платёж отменён. Можно попробовать ещё раз.</p>{/if}
        <p>Продлите пробник на 7 дней: основной трафик безлимитный, обход — 5 ГБ, до 3 устройств.</p>
        <div class="paid-trial-methods" aria-label="Способ оплаты">
          <button class:active={paidTrialMethod==='sbp'} disabled={account?.trial_methods?.sbp === false || paidTrialBusy} on:click={() => paidTrialMethod='sbp'}><img src={`${import.meta.env.BASE_URL}assets/payments/sbp.svg`} alt="" /><span><b>СБП</b><small>Через приложение банка</small></span><em>{#if paidTrialMethod==='sbp'}<ArcIcon name="check" size={14}/>{/if}</em></button>
          <button class:active={paidTrialMethod==='bank_card'} disabled={account?.trial_methods?.bank_card === false || paidTrialBusy} on:click={() => paidTrialMethod='bank_card'}><ArcIcon name="card" size={23}/><span><b>Картой</b><small>Мир, Visa или Mastercard</small></span><em>{#if paidTrialMethod==='bank_card'}<ArcIcon name="check" size={14}/>{/if}</em></button>
        </div>
        <div class="paid-trial-renew"><i><ArcIcon name="check" size={14}/></i><span><b>Автопродление включено</b><small>{paidTrialMethod==='sbp'?'Счёт СБП':'Карта'} сохранится. После пробника — Стандарт на 30 дней за {rub(account?.trial_offer?.renewal_amount_rub)}. Отключить до списания можно в Настройки → Автопродление.</small></span></div>
        {#if paidTrialMessage}<p class="paid-trial-error" role="alert">{paidTrialMessage}</p>{/if}
        <button class="paid-trial-pay" disabled={paidTrialBusy || !account?.trial_offer?.renewal_amount_rub || account?.trial_methods?.[paidTrialMethod] === false} on:click={buyPaidTrial}>{paidTrialBusy?'Создаём платёж…':`Оплатить ${paidTrialMethod==='sbp'?'через СБП':'картой'} · 10 ₽`}</button>
        <button class="paid-trial-later" disabled={paidTrialBusy} on:click={dismissPaidTrial}>Позже</button>
        <small class="paid-trial-legal">Оплачивая, вы принимаете <a href="/legal/user-agreement" target="_blank">Пользовательское соглашение</a>.</small>
        {/if}
      </section>
    </div>
  {/if}

  {#if logoutConfirmOpen}
    <div class="logout-backdrop" transition:fade={{duration: reducedMotion ? 0 : 150}}>
      <section class="logout-dialog" role="dialog" aria-modal="true" aria-labelledby="logout-title" transition:fly={{y:18,duration: reducedMotion ? 0 : 200,easing:cubicOut}}>
        <i><ArcIcon name="logout" size={24} weight="bold" /></i>
        <h2 id="logout-title">Выйти из аккаунта?</h2>
        <p>Вы уверены, что хотите выйти из аккаунта ArcVPN на этом устройстве?</p>
        <div><button class="logout-no" disabled={logoutBusy} on:click={() => logoutConfirmOpen = false}>Нет</button><button class="logout-yes" disabled={logoutBusy} on:click={confirmLogout}>{logoutBusy ? 'Выходим…' : 'Да'}</button></div>
      </section>
    </div>
  {/if}

  {#if referralQrOpen}
    <div class="qr-backdrop" role="presentation" transition:fade={{duration: reducedMotion ? 0 : 150}}>
      <button class="qr-dismiss" aria-label="Закрыть QR-код" on:click={() => referralQrOpen=false}></button>
      <section class="qr-dialog" role="dialog" aria-modal="true" aria-labelledby="qr-title" use:dialogFocus={() => referralQrOpen=false} transition:fly={{y:18,duration: reducedMotion ? 0 : 200,easing:cubicOut}}>
        <button class="qr-close" aria-label="Закрыть" on:click={() => referralQrOpen=false}>×</button>
        <h2 id="qr-title">Ваш QR-код</h2>
        <p>Друг отсканирует его и откроет вашу персональную ссылку ArcVPN.</p>
        <div class="qr-image"><img src={referralQrData} alt="QR-код реферальной ссылки" /><img class="qr-logo" src={`${import.meta.env.BASE_URL}assets/arc-flow/arc-logo.svg`} alt="" /></div>
        <button class="qr-done" on:click={() => referralQrOpen=false}>Понятно</button>
      </section>
    </div>
  {/if}

  {#if $status.loaded && $status.error !== 'unauthorized' && !purchaseOpen && !addonsOpen && !connectOpen && !supportChatOpen}<div class="dock">
    <div class="desktop-brand" aria-hidden="true">
      <img src={`${import.meta.env.BASE_URL}assets/arc-flow/arc-logo.svg`} alt="" />
    </div>
    <nav aria-label="Навигация" use:slidingNavigation={active}>
      <span class="dock-selection" aria-hidden="true"></span>
      {#each tabs as tab}
        <button class:active={active === tab.id} aria-current={active === tab.id ? 'page' : undefined} aria-label={tab.label} title={tab.label} on:click={() => selectTab(tab.id)}>
          <ArcIcon name={tab.icon} size={24} weight={active === tab.id ? 'duotone' : 'regular'} />
        </button>
      {/each}
    </nav>
  </div>{/if}
  {#if $toastMsg}<div class="copy-toast" class:without-dock={purchaseOpen || addonsOpen || connectOpen || supportChatOpen} role="status" aria-live="polite" aria-atomic="true" transition:fly={{y:reducedMotion?0:10,duration:reducedMotion?0:220,easing:cubicOut}}><i><ArcIcon name="check" size={18} weight="bold" /></i><span>{$toastMsg}</span></div>{/if}
</div>

<style>
  .flow-preview {
    --text: #f7f9fd;
    --muted: #8b98aa;
    --faint: #556477;
    --border: rgba(187, 218, 249, .12);
    --surface: rgba(7, 13, 23, .78);
    --safe-top-flow: var(--safe-top);
    --safe-bottom-flow: var(--safe-bottom);
    position: relative;
    min-height: 100dvh;
    overflow-x: hidden;
    padding-left: var(--safe-left);
    padding-right: var(--safe-right);
    color: var(--text);
    background:
      radial-gradient(95% 48% at 50% -10%, rgba(23, 65, 116, .17), transparent 68%),
      radial-gradient(80% 42% at 15% 108%, rgba(26, 88, 145, .12), transparent 72%),
      #02050b;
    font-family: 'Manrope', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    isolation: isolate;
  }
  .grain { position: fixed; z-index: -1; inset: 0; pointer-events: none; opacity: .02; background-image: repeating-linear-gradient(111deg,rgba(255,255,255,.22) 0 1px,transparent 1px 5px),repeating-linear-gradient(27deg,rgba(255,255,255,.12) 0 1px,transparent 1px 7px); mix-blend-mode: soft-light; }
  main { position: relative; z-index: 2; min-height: 100dvh; }
  .screen { min-height: 100dvh; padding: calc(var(--safe-top-flow) + 38px) 20px calc(108px + var(--safe-bottom-flow)); }
  .home-screen { padding-top: calc(var(--safe-top-flow) + 68px); text-align: center; }
  .brand { display: flex; align-items: center; justify-content: center; gap: 8px; margin-bottom: 27px; filter: drop-shadow(0 14px 28px rgba(69,159,225,.2)); }
  .brand img { width: 24px; height: 23px; object-fit: contain; filter: brightness(0) invert(1); }
  .brand span { font-size: 18px; font-weight: 800; letter-spacing: -.045em; }
  .eyebrow { margin: 0; color: var(--muted); font-size: 12px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; }
  .days { display: flex; align-items: baseline; justify-content: center; gap: 9px; margin-top: 3px; }
  .days strong { font-size: 60px; font-weight: 800; line-height: 1; letter-spacing: -.065em; font-variant-numeric: tabular-nums; }
  .days span { font-size: 18px; font-weight: 700; letter-spacing: -.035em; }
  .expires { margin: 7px 0 0; color: var(--muted); font-size: 12.5px; }
  .stats { display: flex; gap: 8px; width: 100%; margin-top: 23px; }
  .stat { min-width: 0; min-height: 44px; display: flex; flex: 1; align-items: center; justify-content: center; gap: 7px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 18px; color: #8192a6; background: rgba(6,11,19,.55); box-shadow: inset 0 1px 0 rgba(255,255,255,.025); backdrop-filter: blur(14px); }
  .stat > span { min-width: 0; display: flex; flex-direction: column; align-items: flex-start; line-height: 1.05; }
  .stat b { overflow: hidden; max-width: 100%; color: var(--text); font-size: 11.5px; font-weight: 750; text-overflow: ellipsis; white-space: nowrap; }
  .stat small { margin-top: 3px; color: var(--faint); font-size: 9px; white-space: nowrap; }
  .actions { display: grid; gap: 11px; margin-top: 30px; }
  .actions button { min-height: 55px; display: flex; align-items: center; justify-content: center; gap: 10px; border-radius: 18px; font-size: 15px; font-weight: 800; letter-spacing: -.018em; }
  .primary { color: #03101d; background: linear-gradient(128deg,#b3e4ff 0%,#72c5f4 48%,#448fcf 100%); box-shadow: inset 0 1px 0 rgba(255,255,255,.7),0 18px 44px -25px rgba(71,172,239,.9); }
  .secondary { color: #88cff8; border: 1px solid rgba(105,190,244,.58); background: rgba(6,15,27,.2); box-shadow: inset 0 1px 0 rgba(255,255,255,.035); backdrop-filter: blur(11px); }
  .shortcuts { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 34px; }
  .shortcut { position: relative; min-width: 0; min-height: 145px; overflow: hidden; padding: 17px 15px; border: 1px solid var(--border); border-radius: 24px; color: var(--text); background: linear-gradient(150deg,rgba(255,255,255,.035),transparent 43%),rgba(7,13,23,.78); box-shadow: inset 0 1px 0 rgba(255,255,255,.04); backdrop-filter: blur(18px); text-align: left; }
  .shortcut::before { content: ''; position: absolute; right: -16px; bottom: -18px; width: 132px; height: 126px; border-radius: 50%; background: radial-gradient(circle,rgba(101,196,247,.2) 0%,rgba(46,132,198,.1) 38%,transparent 70%); filter: blur(8px); }
  .shortcut::after { content: ''; position: absolute; right: -25%; bottom: -60%; width: 145px; height: 145px; border-radius: 50%; background: radial-gradient(circle,rgba(63,154,220,.18),transparent 67%); }
  .shortcut-copy { position: relative; z-index: 3; display: flex; align-items: flex-start; flex-direction: column; }
  .shortcut-copy b { max-width: 112px; font-size: 13.5px; font-weight: 800; line-height: 1.2; letter-spacing: -.025em; }
  .shortcut-copy i { width: 48px; height: 32px; display: grid; place-items: center; margin-top: 17px; border: 1px solid rgba(255,255,255,.1); border-radius: 14px; color: #dce9f5; background: rgba(255,255,255,.075); }
  .shortcut img { position: absolute; z-index: 2; right: -19px; bottom: -13px; width: 119px; height: 119px; object-fit: contain; pointer-events: none; filter: drop-shadow(0 0 13px rgba(95,189,244,.16)) drop-shadow(0 18px 18px rgba(0,0,0,.3)); }

  .inner-screen { text-align: left; }
  .section-head { position: relative; text-align: center; }
  .section-head h1 { margin: 0; font-size: 31px; font-weight: 800; line-height: 1.05; letter-spacing: -.055em; text-align: center; }
  .referral-hero, .support-hero { position: relative; min-height: 190px; overflow: hidden; margin-top: 28px; padding: 23px; border: 1px solid rgba(146,200,242,.16); border-radius: 28px; background: linear-gradient(135deg,rgba(42,115,179,.22),rgba(7,13,23,.82) 58%); box-shadow: inset 0 1px 0 rgba(255,255,255,.05); }
  .referral-hero::before, .support-hero::before { content: ''; position: absolute; right: -45px; bottom: -60px; width: 240px; height: 240px; border-radius: 50%; background: radial-gradient(circle,rgba(92,187,241,.22),rgba(35,105,171,.08) 48%,transparent 70%); filter: blur(10px); }
  .referral-copy { position: relative; z-index: 2; max-width: 190px; }
  .support-hero > div > span { color: #91a5b8; font-size: 10.5px; font-weight: 700; }
  .referral-copy p { max-width: 150px; margin: 8px 0 0; color: #9eacbb; font-size: 11px; line-height: 1.45; }
  .referral-hero img.referral-gift-art { position: absolute; right: -24px; bottom: -18px; width: 205px; height: 205px; object-fit: contain; filter: drop-shadow(0 0 18px rgba(87,180,237,.2)); animation: referralFloat 4.6s ease-in-out infinite; }
  @keyframes referralFloat { 0%,100% { transform: translate3d(0,2px,0) rotate(-1deg); } 50% { transform: translate3d(0,-9px,0) rotate(1.5deg); } }
  .metric-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; }
  .metric-grid article { padding: 17px 18px; border: 1px solid var(--border); border-radius: 21px; background: rgba(7,13,23,.72); }
  .metric-grid span { display: block; color: var(--muted); font-size: 10px; }
  .metric-grid strong { display: inline-block; margin-top: 7px; font-size: 25px; line-height: 1; }
  .metric-grid small { margin-left: 5px; color: var(--faint); font-size: 10px; }
  .content-block { margin-top: 24px; }
  .block-title, .section-label { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; color: #7dbce6; }
  .block-title > div { display: flex; flex-direction: column; }
  .block-title span, .section-label span { color: var(--text); font-size: 13px; font-weight: 800; }
  .block-title small, .section-label small { margin-top: 2px; color: var(--faint); font-size: 9.5px; }
  .link-switch { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; margin-bottom: 9px; padding: 4px; border: 1px solid var(--border); border-radius: 15px; background: rgba(7,13,23,.68); }
  .link-switch button { min-height: 44px; border-radius: 12px; color: #667487; font-size: 10.5px; font-weight: 750; }
  .link-switch button.active { color: #07131f; background: linear-gradient(135deg,#b5e5ff,#70c2ef); box-shadow: inset 0 1px 0 rgba(255,255,255,.62); }
  .referral-link { width: 100%; min-height: 58px; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 0 10px 0 16px; border: 1px solid var(--border); border-radius: 18px; background: rgba(8,15,26,.82); color: #b5c1ce; }
  .referral-link span { overflow: hidden; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
  .referral-link i { width: 40px; height: 40px; display: grid; flex: none; place-items: center; border-radius: 13px; color: #0a1a28; background: #75c6f3; }
  .qr-referral { width:100%; min-height:46px; display:flex; align-items:center; justify-content:center; gap:8px; margin-top:12px; border:0; color:#dceefb; background:transparent; font-size:11.5px; font-weight:800; }
  .support-hero { min-height: 205px; }
  .support-hero > div { position: relative; z-index: 2; max-width: 205px; }
  .support-hero h2 { margin: 7px 0 0; font-size: 27px; letter-spacing: -.04em; }
  .support-hero p { max-width: 190px; margin: 7px 0 15px; color: #9eacbb; font-size: 10.5px; line-height: 1.45; }
  .support-hero button { min-height: 44px; display: inline-flex; align-items: center; gap: 8px; padding: 0 14px; border-radius: 14px; color: #071521; background: #79caf5; font-size: 11px; font-weight: 800; }
  .support-hero img { position: absolute; right: -42px; bottom: -35px; width: 205px; height: 205px; object-fit: contain; filter: drop-shadow(0 0 20px rgba(87,180,237,.16)); }
  .faq-section { margin-top: 25px; }
  .section-label small { margin: 0; }
  .faq { width: 100%; display: flex; align-items: flex-start; gap: 12px; padding: 16px 15px; border: 1px solid var(--border); border-radius: 18px; background: rgba(7,13,23,.7); text-align: left; }
  .faq + .faq { margin-top: 9px; }
  .faq-number { width: 25px; height: 25px; display: grid; flex: none; place-items: center; border-radius: 9px; color: #80ccf7; background: rgba(80,174,232,.13); font-size: 10px; font-weight: 800; }
  .faq-copy { min-width: 0; display: flex; flex: 1; flex-direction: column; padding-top: 3px; }
  .faq-copy b { font-size: 12px; }
  .faq-copy small { margin-top: 9px; color: #8f9dae; font-size: 10.5px; line-height: 1.5; }
  .faq > i { padding-top: 3px; color: #718094; transition: transform .2s ease; }
  .faq.open > i { transform: rotate(90deg); }

  .profile-card { display: flex; align-items: center; gap: 12px; margin-top: 27px; padding: 15px; border: 1px solid rgba(146,200,242,.16); border-radius: 22px; background: linear-gradient(135deg,rgba(42,115,179,.19),rgba(7,13,23,.78)); }
  .avatar { width: 46px; height: 46px; display: grid; flex: none; place-items: center; border-radius: 16px; color: #07131f; background: linear-gradient(135deg,#b5e6ff,#62b8ec); font-size: 17px; font-weight: 800; }
  .avatar-photo { object-fit: cover; }
  .profile-card > div:nth-child(2) { min-width: 0; display: flex; flex: 1; flex-direction: column; }
  .profile-card strong { font-size: 14px; }
  .profile-card span { margin-top: 3px; color: var(--muted); font-size: 10px; }
  .settings-group { margin-top: 22px; overflow: hidden; border: 1px solid var(--border); border-radius: 22px; background: rgba(7,13,23,.7); }
  .settings-group h2 { padding: 14px 16px 8px; color: #647287; font-size: 9px; font-weight: 800; letter-spacing: .14em; text-transform: uppercase; }
  .recurring-card{display:flex;align-items:center;gap:13px;margin-top:20px;padding:17px;border:1px solid var(--border);border-radius:23px;background:rgba(7,13,23,.72)}.recurring-card>i{display:grid;place-items:center;width:48px;height:48px;flex:none;border-radius:50%;color:#94d5f9;background:rgba(80,174,232,.12)}.recurring-card>span{min-width:0;display:flex;flex:1;flex-direction:column;gap:5px}.recurring-card small{color:#7f91a4;font-size:10px}.recurring-card b{font-size:13px}.recurring-card>em{display:grid;place-items:center;width:28px;height:28px;border-radius:50%;color:#082016;background:#72d3a3}.recurring-card.enabled{background:linear-gradient(135deg,rgba(61,150,207,.13),rgba(7,13,23,.72))}.recurring-note{margin-top:12px;padding:17px 18px;border-radius:21px;background:rgba(255,255,255,.035)}.recurring-note b{font-size:11px}.recurring-note p{margin:7px 0 0;color:#8292a5;font-size:10px;line-height:1.55}.danger-action.confirm{color:#fff;background:rgba(224,91,101,.22)}
  .setting-row { width: 100%; min-height: 58px; display: flex; align-items: center; gap: 11px; padding: 9px 15px; color: #7e8da0; text-align: left; }
  .setting-row + .setting-row { border-top: 1px solid rgba(255,255,255,.06); }
  .setting-row > i { width: 34px; height: 34px; display: grid; flex: none; place-items: center; border-radius: 12px; color: #83cdf7; background: rgba(80,174,232,.12); }
  .setting-row > i.telegram { color: #57b6ee; }
  .setting-row > span { min-width: 0; display: flex; flex: 1; flex-direction: column; }
  .setting-row b { color: var(--text); font-size: 11.5px; }
  .setting-row small { margin-top: 2px; color: var(--faint); font-size: 9.5px; }
  .setting-row em { color: #6fc3f2; font-size: 10px; font-style: normal; font-weight: 800; }
  .setting-row em.connected { width: 27px; height: 27px; display: grid; place-items: center; border-radius: 10px; color: #092216; background: #71d5a4; }
  button:disabled { cursor: default; opacity: .55; }
  .empty-connect { display: flex; align-items: center; flex-direction: column; padding: 25px 20px; border: 1px solid var(--border); border-radius: 22px; background: rgba(5,11,20,.5); text-align: center; }
  .empty-connect > :global(.arc-icon) { width: 48px; height: 48px; border-radius: 16px; color: #8fcff4; background: rgba(80,174,232,.11); }
  .empty-connect h3 { margin: 13px 0 6px; font-size: 15px; }
  .empty-connect p { max-width: 290px; margin: 0; color: #8291a3; font-size: 10.5px; line-height: 1.5; }

  .dock { position: fixed; z-index: 20; left: 50%; bottom: calc(var(--safe-bottom-flow) + 12px); width: min(100%,460px); padding: 0 16px; transform: translateX(-50%); }
  .dock nav { position:relative; isolation:isolate; display: flex; gap: 4px; padding: 7px; border: 1px solid rgba(163,207,248,.14); border-radius: 25px; background: rgba(5,11,20,.82); box-shadow: 0 24px 70px -28px rgba(0,0,0,.92),inset 0 1px 0 rgba(255,255,255,.045); backdrop-filter: blur(24px); }
  .dock button { min-width: 0; min-height: 52px; display: grid; flex: 1; place-items: center; border-radius: 18px; color: #8090a3; transition: flex .22s ease, color .22s ease, background .22s ease, transform .12s ease; }
  .dock button.active { flex: 1.18; color: #071321; background: linear-gradient(135deg,#b4e5ff,#64bdf0); box-shadow: inset 0 1px 0 rgba(255,255,255,.66),0 9px 26px -15px rgba(82,180,240,.9); }
  .desktop-brand { display: none; }
  button:focus-visible { outline: 2px solid #9bd9ff; outline-offset: 3px; }
  button:active { transform: scale(.985); }
  /* Arc surfaces: depth comes from tone, never from permanent outlines. */
  .flow-preview {
    --muted: #adb8c7;
    --faint: #8290a3;
    --surface: #0a111b;
    --surface-raised: #101a27;
    --hairline: rgba(214,233,255,.07);
    --radius-shell: 40px;
    --radius-card: 24px;
    --radius-inner: 16px;
    --radius-control: 12px;
    --radius-pill: 999px;
    background: #03070e;
  }
  .aurora { position: fixed; z-index: -4; inset: 0; overflow: hidden; pointer-events: none; }
  .aurora::after { content: ''; position: absolute; inset: 0; background: radial-gradient(ellipse 62% 72% at 50% 48%,#03070e 0 58%,rgba(3,7,14,.98) 69%,rgba(3,7,14,.62) 83%,transparent 100%); }
  .aurora-blob { position: absolute; display: block; opacity: .2; filter: blur(76px); will-change: border-radius, transform; }
  .blob-one { top: -10%; left: -44%; width: 62vw; min-width: 230px; max-width: 360px; height: 58vh; background: #2d78bb; animation: aurora-one 25s ease-in-out infinite alternate; }
  .blob-two { top: 16%; right: -46%; width: 66vw; min-width: 250px; max-width: 390px; height: 62vh; opacity: .17; background: #6bbde9; animation: aurora-two 31s ease-in-out infinite alternate; }
  .blob-three { bottom: -24%; left: 8%; width: 84vw; max-width: 430px; height: 34vh; opacity: .13; background: #245d96; animation: aurora-three 36s ease-in-out infinite alternate; }
  @keyframes aurora-one { 0% { border-radius: 44% 56% 63% 37%/47% 38% 62% 53%; transform: translate3d(-9%,0,0) rotate(-7deg) scale(.93); } 50% { border-radius: 64% 36% 41% 59%/38% 61% 39% 62%; transform: translate3d(5%,38%,0) rotate(12deg) scale(1.05); } 100% { border-radius: 37% 63% 56% 44%/61% 42% 58% 39%; transform: translate3d(-4%,78%,0) rotate(-14deg) scale(.96); } }
  @keyframes aurora-two { 0% { border-radius: 61% 39% 36% 64%/43% 59% 41% 57%; transform: translate3d(7%,-14%,0) rotate(5deg) scale(.9); } 52% { border-radius: 39% 61% 67% 33%/63% 37% 58% 42%; transform: translate3d(-5%,22%,0) rotate(-14deg) scale(1.08); } 100% { border-radius: 55% 45% 39% 61%/35% 56% 44% 65%; transform: translate3d(4%,62%,0) rotate(10deg) scale(.98); } }
  @keyframes aurora-three { 0% { border-radius: 36% 64% 51% 49%/62% 43% 57% 38%; transform: translate3d(-32%,8%,0) rotate(-9deg); } 50% { border-radius: 58% 42% 65% 35%/42% 65% 35% 58%; transform: translate3d(2%,-8%,0) rotate(15deg) scale(1.08); } 100% { border-radius: 47% 53% 34% 66%/57% 39% 61% 43%; transform: translate3d(34%,5%,0) rotate(-5deg) scale(.95); } }

  .flow-preview button, .flow-preview article, .flow-preview section, .flow-preview nav, .flow-preview input, .flow-preview textarea, .link-switch, .empty-connect { border: 0; }
  .flow-preview .stat, .flow-preview .shortcut, .flow-preview .referral-hero, .flow-preview .support-hero, .flow-preview .metric-grid article, .flow-preview .link-switch, .flow-preview .referral-link, .flow-preview .faq, .flow-preview .profile-card, .flow-preview .settings-group, .flow-preview .device-summary, .flow-preview .registered-device, .flow-preview .preference-list > button, .flow-preview .email-connected, .flow-preview .email-form, .flow-preview .agreement, .flow-preview .empty-connect, .flow-preview .dock nav, .flow-preview .chat-message, .flow-preview .chat-compose, .flow-preview .purchase-config, .flow-preview .purchase-total, .flow-preview .plan-card { border: 1px solid var(--hairline); }
  .screen { padding-inline: 20px; }
  .home-screen { padding-top: calc(var(--safe-top-flow) + 120px); }
  .brand { margin-bottom: 25px; filter: none; }
  .brand img { width: 21px; height: 20px; }
  .eyebrow, .expires, .referral-copy p, .support-hero p, .block-title small, .section-label small, .faq-copy small, .profile-card span, .setting-row small { color: var(--muted); }
  .stat { min-height: 54px; border-radius: 18px; color: #99abc0; background: var(--surface); box-shadow: none; backdrop-filter: blur(16px); }
  .stat small { color: var(--faint); }
  .actions button { border-radius: 18px; }
  .flow-preview .secondary { color: #a8daf7; border: 1px solid rgba(105,190,244,.52); background: transparent; box-shadow: inset 0 1px 0 rgba(255,255,255,.025); backdrop-filter: none; }
  .shortcuts { margin-top: 26px; }
  .shortcut { min-height: 104px; padding: 13px 14px; border-radius: 23px; background: var(--surface); box-shadow: none; backdrop-filter: blur(18px); }
  .shortcut::after, .referral-hero::before, .support-hero::before { display: none; }
  .shortcut::before { display: block; right: -34px; bottom: -42px; width: 158px; height: 132px; border-radius: 50%; opacity: .08; background: radial-gradient(circle,rgba(118,202,247,.82) 0%,rgba(50,116,176,.38) 43%,transparent 74%); filter: blur(48px); }
  .shortcut-copy b { display:flex;align-items:flex-start;min-height:32px;font-size: 13px; }
  .shortcut-copy i { width: 48px; height: 30px; margin-top: 10px; border: 0; border-radius: 12px; color: #e1edf6; background: rgba(255,255,255,.08); box-shadow: inset 0 1px 0 rgba(255,255,255,.025); }
  .shortcut img { right: -14px; bottom: -18px; width: 116px; height: 116px; filter: drop-shadow(0 14px 18px rgba(0,0,0,.38)); }
  .referral-hero, .support-hero { border-radius: 27px; background: linear-gradient(145deg,#132235,#09111c 62%); box-shadow: none; }
  .referral-hero img, .support-hero img { filter: drop-shadow(0 18px 22px rgba(0,0,0,.3)); }
  .metric-grid article { border-radius: 21px; background: var(--surface); }
  .link-switch { border-radius: 18px; background: var(--surface); }
  .link-switch button { border-radius: 10px; }
  .referral-link { border-radius: 20px; background: var(--surface); color: #c4ced9; }
  .referral-link i { border-radius: 10px; }
  .setting-row + .setting-row { border-top: 0; }
  .support-hero button { border-radius: 13px; }
  .faq { border-radius: 20px; background: var(--surface); }
  .profile-card { border-radius: 23px; background: linear-gradient(135deg,#132235,#0a121e); }
  .avatar { border-radius: 11px; }
  .settings-group { border-radius: 24px; background: var(--surface); }
  .settings-group h2 { color: #fff; opacity: 1; font-size: 8.5px; font-weight: 500; letter-spacing: .16em; }
  .setting-row { min-height: 62px; }
  .setting-row > i { border-radius: 11px; }
  .setting-row em.connected { border-radius: 8px; }
  .empty-connect { background: var(--surface); }
  .empty-connect { border-radius: 22px; }
  .dock nav { border-radius: 27px; background: rgba(8,15,24,.9); box-shadow: 0 24px 70px -28px rgba(0,0,0,.92); }
  .dock button { border-radius: 20px; }

  .subpage-head { position: relative; display: flex; align-items: flex-start; justify-content: center; gap: 12px; }
  .subpage-head > div { width: 100%; text-align: center; }
  .settings-error, .form-message { margin: 14px 0 0; padding: 11px 13px; border-radius: 12px; color: #d8e3ed; background: #172131; font-size: 10.5px; line-height: 1.4; }
  .subpage-intro { margin: 24px 0 18px; color: var(--muted); font-size: 11px; line-height: 1.55; }
  .device-summary { display: grid; grid-template-columns: auto 1fr auto; align-items: baseline; gap: 8px; padding: 18px; border-radius: 23px; background: linear-gradient(135deg,#15273a,#0b141f); }
  .device-summary strong { font-size: 34px; letter-spacing: -.05em; }
  .device-summary span { color: #c8d2dd; font-size: 11px; font-weight: 700; }
  .device-summary small { color: var(--muted); font-size: 9.5px; }
  .device-list { display: grid; gap: 8px; margin-top: 12px; }
  details.device-list summary { cursor: pointer; font-size: 13px; padding: 10px 0; color: var(--muted); }
  details.device-list .device-actions button { min-height: 40px; font-size: 12px; color: #beebff; background: #173857; }
  details.device-list .device-actions button:disabled { opacity: .6; }
  details.device-list b { overflow-wrap: anywhere; }
  .registered-device { display: grid; grid-template-columns: 42px minmax(0,1fr); align-items: center; gap: 10px 11px; min-height: 70px; padding: 12px; border-radius: 22px; background: var(--surface); }
  .registered-device > i { width: 42px; height: 42px; display: grid; flex: none; place-items: center; border-radius: 10px; color: #9dd9fb; background: #142538; }
  .registered-device > span { min-width: 0; display: flex; flex: 1; flex-direction: column; }
  .registered-device b { font-size: 12px; }
  .registered-device small { margin-top: 3px; overflow: hidden; color: var(--muted); font-size: 9.5px; text-overflow: ellipsis; white-space: nowrap; }
  .device-name-input { width: 100%; height: 34px; padding: 0 11px; border-radius: 12px; outline: none; color: var(--text); background: rgba(146,211,248,.08); font: inherit; font-size: 11px; }
  .device-name-input:focus { box-shadow: 0 0 0 2px rgba(145,215,251,.18); }
  .device-actions { grid-column: 2; display: flex; flex-wrap: wrap; gap: 6px; }
  .device-actions button { min-height: 32px; padding: 0 12px; border-radius: 14px; color: #acd9f3; background: rgba(135,202,240,.07); font-size: 8.5px; font-weight: 750; }
  .device-actions button:last-child { color: #aab9c7; background: rgba(255,255,255,.035); }
  .device-actions button.confirm { color: #ffc0c0; background: rgba(241,125,125,.1); }
  .device-actions .link-toggle { background:#173857; color:#beebff; }
  .device-links, .link-info { grid-column:1/-1; }
  .device-links { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; border-top:1px solid #203044; padding-top:10px; }
  .device-links p, .link-info { grid-column:1/-1; margin:0; color:#bcccdc; font-size:12px; line-height:1.5; }
  .device-links button { display:flex; align-items:center; justify-content:center; gap:6px; background:#163451; color:#c7ebff; border-radius:14px; min-height:42px; font-size:12px; font-weight:700; }
  .device-links button:hover, .device-actions .link-toggle:hover { background:#214766; }
  .registered-device button:focus-visible { outline:2px solid #9dd9fb; outline-offset:2px; }
  .empty-state { padding: 28px 18px; border-radius: 20px; color: var(--muted); background: var(--surface); font-size: 11px; text-align: center; }
  .subpage-primary { width: 100%; min-height: 52px; display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 12px; border-radius: 17px; color: #07131e; background: linear-gradient(128deg,#b4e5ff,#69bff0); font-size: 12px; font-weight: 800; }
  .preference-list { display: grid; gap: 8px; }
  .preference-list > button { min-height: 72px; display: flex; align-items: center; gap: 14px; padding: 13px 15px; border-radius: 21px; color: var(--text); background: var(--surface); text-align: left; }
  .preference-list span { display: flex; flex: 1; flex-direction: column; }
  .preference-list b { font-size: 12px; }
  .preference-list small { margin-top: 4px; color: var(--muted); font-size: 9.5px; line-height: 1.35; }
  .preference-list > button > i { box-sizing: border-box; width: 46px; height: 26px; flex: 0 0 46px; padding: 3px; border-radius: 999px; background: #26313e; transition: background .2s ease; }
  .preference-list > button > i em { display: block; width: 20px; height: 20px; border-radius: 50%; background: #8996a5; transition: transform .2s ease, background .2s ease; }
  .preference-list > button > i.on { background: #488fbe; }
  .preference-list > button > i.on em { transform: translateX(20px); background: #e6f5ff; }
  .email-connected { display: flex; align-items: center; gap: 12px; padding: 16px; border-radius: 22px; background: var(--surface); }
  .email-connected > i { width: 44px; height: 44px; display: grid; place-items: center; border-radius: 11px; color: #9bd9fc; background: #142538; }
  .email-connected span { min-width: 0; display: flex; flex: 1; flex-direction: column; }
  .email-connected small { color: var(--muted); font-size: 9px; }
  .email-connected b { margin-top: 3px; overflow: hidden; font-size: 12px; text-overflow: ellipsis; }
  .email-connected em { width: 28px; height: 28px; display: grid; place-items: center; border-radius: 8px; color: #082116; background: #6ed39e; }
  .email-form { display: grid; gap: 12px; padding: 16px; border-radius: 23px; background: var(--surface); }
  .email-form label { display: grid; gap: 7px; }
  .email-form label span { color: #aab7c5; font-size: 9.5px; font-weight: 700; }
  .email-form input { width: 100%; min-height: 48px; padding: 0 13px; border-radius: 12px; outline: 0; color: var(--text); background: var(--surface-raised); font: inherit; font-size: 12px; }
  .email-form input:focus { box-shadow: 0 0 0 2px rgba(126,198,239,.55); }
  .email-form > button { min-height: 48px; border-radius: 12px; color: #07131e; background: #8ed3f7; font-size: 11.5px; font-weight: 800; }
  .danger-action { width: 100%; min-height: 48px; margin-top: 10px; border-radius: 15px; color: #f3a4a4; background: #211217; font-size: 11px; font-weight: 800; }
  .agreement { margin-top: 24px; padding: 19px; border-radius: 24px; background: var(--surface); }
  .agreement-meta { display: flex; flex-direction: column; gap: 3px; }
  .agreement-meta span { font-size: 10px; font-weight: 800; }
  .agreement-meta small { color: var(--muted); font-size: 9px; }
  .agreement h2 { margin: 21px 0 10px; font-size: 22px; letter-spacing: -.04em; }
  .agreement p { margin: 0; color: #b7c1cc; font-size: 10.5px; line-height: 1.58; }
  .agreement button,.agreement-link { width: 100%; min-height: 48px; display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 20px; border-radius: 15px; color: #b9e2fb; background: var(--surface-raised); font-size: 11px; font-weight: 800; text-decoration: none; }
  .agreement button { margin-top: 10px; }
  .login-screen { display: flex; justify-content: center; flex-direction: column; max-width: 460px; margin: auto; padding-bottom: calc(42px + var(--safe-bottom-flow)); }
  .session-loading{display:flex;align-items:center;justify-content:center;flex-direction:column;min-height:100dvh;text-align:center}.session-loading .brand{margin-bottom:24px}.session-loading>i{width:28px;height:28px;border:2px solid rgba(143,215,251,.18);border-top-color:#8fd7fb;border-radius:50%;animation:payment-spin .8s linear infinite}.session-loading>p{margin:12px 0 0;color:var(--muted);font-size:10px}
  .login-screen .brand img { width: 30px; height: 30px; object-fit: contain; }
  .login-copy { text-align: center; }
  .login-copy h1 { margin: 0; font-size: 38px; line-height: 1.04; letter-spacing: -.055em; }
  .login-copy > span { display: block; max-width: 340px; margin: 14px auto 0; color: var(--muted); font-size: 11px; line-height: 1.55; }
  .telegram-login { width: 100%; min-height: 52px; display: flex; align-items: center; justify-content: center; gap: 9px; margin-top: 28px; border: 1px solid rgba(143,215,251,.42); border-radius: 16px; color: #07131d; background: linear-gradient(125deg,#a9e2ff,#69bdec); font-size: 12px; font-weight: 850; box-shadow: 0 16px 40px rgba(55,157,217,.13); }
  .telegram-login:hover { border-color: #d8f2ff; filter: brightness(1.04); }
  .telegram-login:focus-visible { outline: 2px solid #d8f2ff; outline-offset: 3px; }
  .telegram-login-state { margin: 10px 0 0; color: var(--muted); text-align: center; font-size: 10px; }
  .paid-trial-backdrop{position:fixed;z-index:95;inset:0;display:grid;place-items:center;padding:20px;background:rgba(1,5,10,.72);backdrop-filter:blur(18px)}.paid-trial-card{box-sizing:border-box;width:min(100%,500px);padding:28px;border:1px solid rgba(157,218,255,.15);border-radius:30px;background:linear-gradient(150deg,#111d2a,#080f18 72%);box-shadow:0 35px 110px rgba(0,0,0,.62)}.paid-trial-kicker{color:#80c9f4;font-size:9px;font-weight:900;letter-spacing:.14em}.paid-trial-card h2{margin:10px 0 8px;font-size:30px;line-height:1.08;letter-spacing:-.045em}.paid-trial-card>p{margin:0;color:#aab8c6;font-size:12px;line-height:1.55}.paid-trial-methods{display:grid;gap:9px;margin-top:22px}.paid-trial-methods button{display:grid;grid-template-columns:42px 1fr 24px;align-items:center;gap:11px;min-height:68px;padding:10px 14px;border:1px solid rgba(174,211,241,.1);border-radius:20px;color:#fff;background:rgba(255,255,255,.025);text-align:left}.paid-trial-methods button.active{border-color:#83cdf7;background:rgba(105,191,240,.08)}.paid-trial-methods img{width:32px;height:32px}.paid-trial-methods span{display:flex;flex-direction:column;gap:3px}.paid-trial-methods small,.paid-trial-renew small{color:#91a3b4;font-size:10px}.paid-trial-methods em{display:grid;place-items:center;width:24px;height:24px;border-radius:50%;background:#96d8ff;color:#07111b;font-style:normal}.paid-trial-renew{display:flex;align-items:center;gap:11px;margin-top:14px;padding:13px;border-radius:17px;background:rgba(139,196,235,.06)}.paid-trial-renew>i{display:grid;place-items:center;flex:0 0 29px;height:29px;border-radius:50%;color:#07111b;background:#96d8ff}.paid-trial-renew span{display:flex;flex-direction:column;gap:3px}.paid-trial-pay{width:100%;min-height:56px;margin-top:18px;border:0;border-radius:18px;color:#07131d;background:linear-gradient(125deg,#b6e7ff,#6bc0ef);font-weight:900}.paid-trial-later{width:100%;min-height:52px;margin-top:10px;border:1px solid #3c6f8f;border-radius:18px;color:#a9dcfa;background:transparent;font-weight:850}.paid-trial-later:hover{border-color:#8bd3fa;background:rgba(112,199,244,.06)}.paid-trial-error{margin-top:12px!important;color:#ffadb4!important}.paid-trial-legal{display:block;margin-top:12px;color:#74899c;font-size:9px;text-align:center}.paid-trial-legal a{color:#9bd9ff}
  .paid-trial-banner{display:flex;align-items:center;justify-content:space-between;width:100%;margin-top:18px;padding:16px 18px;border:1px solid rgba(136,211,253,.28);border-radius:21px;color:#fff;background:linear-gradient(120deg,rgba(89,176,225,.14),rgba(7,17,27,.75));text-align:left}.paid-trial-banner span{display:flex;flex-direction:column;gap:3px}.paid-trial-banner small{color:#82cef8;font-size:8px;font-weight:900;letter-spacing:.12em}.paid-trial-banner b{font-size:15px}.paid-trial-banner em{color:#8fa4b6;font-size:9px;font-style:normal}.paid-trial-banner>i{display:grid;place-items:center;width:36px;height:36px;border-radius:50%;color:#07111b;background:#98d9ff}
  .trial-pre-expiry-offer{width:100%;margin-top:16px;display:flex;flex-direction:column;gap:8px}
  .trial-pre-expiry-btn{display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;padding:15px 18px;border:1px solid rgba(136,211,253,.38);border-radius:18px;color:#07111b;background:#98d9ff;font-size:15px;font-weight:800;text-align:left;cursor:pointer;transition:background .15s ease,transform .15s ease}
  .trial-pre-expiry-btn:hover{background:#b1e3ff}
  .trial-pre-expiry-btn:active{transform:scale(.99)}
  .trial-pre-expiry-btn:focus-visible{outline:2px solid #fff;outline-offset:2px}
  .trial-pre-expiry-btn>i{display:grid;place-items:center;width:30px;height:30px;flex-shrink:0;border-radius:50%;color:#98d9ff;background:#07111b}
  .trial-pre-expiry-note{margin:0;padding:0 4px;color:#a8bccd;font-size:12px;line-height:1.45;text-align:left}
  .discount-offer-note{margin:0 0 10px!important;color:#a8d7f5!important;font-size:12px!important;line-height:1.45;text-align:left!important}
  .plan-card del{color:#8fa2b5;text-decoration:line-through}
  .pre-expiry-gate{display:flex;flex-direction:column;gap:14px;margin-top:20px;padding:22px 20px;border:1px solid rgba(157,218,255,.16);border-radius:22px;background:rgba(15,27,40,.86);color:#e9f4fc}
  .pre-expiry-gate strong{display:block;font-size:16px;font-weight:800}
  .pre-expiry-gate p{margin:6px 0 0;color:#9eb3c6;font-size:13px;line-height:1.45}
  .pre-expiry-catalog-btn{min-height:48px;padding:0 18px;border:0;border-radius:16px;color:#07111b;background:#98d9ff;font-size:14px;font-weight:800;cursor:pointer}
  .pre-expiry-catalog-btn:hover{background:#b1e3ff}
  .pre-expiry-catalog-btn:focus-visible{outline:2px solid #fff;outline-offset:2px}
  .logout-row>i svg{width:21px;height:21px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}.logout-row b{color:#b9ddf2}.logout-backdrop{position:fixed;z-index:120;inset:0;display:grid;place-items:center;padding:20px;background:rgba(1,5,10,.72);backdrop-filter:blur(18px)}.logout-dialog{box-sizing:border-box;width:min(100%,430px);padding:28px;border:1px solid rgba(157,218,255,.15);border-radius:28px;background:linear-gradient(150deg,#111d2a,#080f18 72%);text-align:center;box-shadow:0 35px 110px rgba(0,0,0,.62)}.logout-dialog>i{display:grid;place-items:center;width:50px;height:50px;margin:0 auto 16px;border-radius:16px;color:#9bdcff;background:rgba(117,199,245,.09)}.logout-dialog h2{margin:0;font-size:27px}.logout-dialog p{margin:10px auto 22px;max-width:330px;color:#9aacbc;font-size:12px;line-height:1.55}.logout-dialog>div{display:grid;grid-template-columns:1fr 1fr;gap:10px}.logout-dialog button{min-height:52px;border-radius:17px;font-weight:900}.logout-no{border:1px solid #39637e;color:#aadcf8;background:transparent}.logout-yes{border:0;color:#08131c;background:#91d5fa}
  .qr-backdrop{position:fixed;z-index:122;inset:0;display:grid;place-items:center;padding:20px;background:rgba(1,5,10,.76);backdrop-filter:blur(18px)}.qr-dialog{position:relative;box-sizing:border-box;width:min(100%,420px);padding:28px;border:1px solid rgba(157,218,255,.15);border-radius:30px;background:linear-gradient(150deg,#111d2a,#080f18 72%);text-align:left;box-shadow:0 35px 110px rgba(0,0,0,.62)}.qr-dialog h2{margin:0;font-size:27px}.qr-dialog>p{margin:8px 34px 20px 0;color:#9aacbc;font-size:12px;line-height:1.5}.qr-close{position:absolute;top:15px;right:15px;width:38px;height:38px;border-radius:50%;color:#a9bac8;background:rgba(255,255,255,.06);font-size:24px}.qr-image{position:relative;overflow:hidden;padding:12px;border-radius:25px;background:#fff}.qr-image>img:first-child{display:block;width:100%;border-radius:14px}.qr-logo{position:absolute;left:50%;top:50%;width:44px;height:44px;padding:10px;border-radius:14px;background:#081522;transform:translate(-50%,-50%);object-fit:contain}.qr-done{width:100%;min-height:52px;margin-top:18px;border-radius:18px;color:#06111c;background:#91d5fa;font-weight:900}
  .qr-dismiss{position:absolute;inset:0;width:100%;height:100%;background:transparent}.qr-dialog{z-index:1}
  @media(max-width:700px){.paid-trial-card{padding:23px;border-radius:25px}.logout-dialog{padding:24px}}
  .login-divider { display: flex; align-items: center; gap: 12px; margin: 18px 4px 0; color: var(--faint); font-size: 9px; }
  .login-divider::before,.login-divider::after { content: ''; height: 1px; flex: 1; background: var(--hairline); }
  .login-form { margin-top: 28px; }
  .login-help { margin: 13px 5px 0; color: var(--faint); font-size: 9.5px; line-height: 1.45; }
  .support-chat { display: flex; flex-direction: column; gap: 8px; min-height: calc(100dvh - var(--safe-top-flow) - 250px); padding: 22px 0 176px; }
  .chat-day { width: 100%; display: flex; align-items: center; gap: 10px; color: var(--faint); font-size: 8.5px; font-weight: 700; }
  .chat-day::before, .chat-day::after { content: ''; height: 1px; flex: 1; background: var(--hairline); }
  .chat-day span { padding: 5px 8px; border-radius: 8px; background: var(--surface); }
  .chat-row { width: 100%; display: flex; align-items: flex-end; gap: 8px; }
  .chat-row.mine { justify-content: flex-end; }
  .chat-message { max-width: 82%; padding: 12px 13px 9px; border-radius: 18px 18px 18px 7px; background: #101a27; }
  .chat-message.mine { border-radius: 18px 18px 7px 18px; background: #173c59; }
  .chat-message p { margin: 0; color: #fff; font-size: 11px; font-weight: 500; line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
  .chat-message > b { display: block; margin-bottom: 4px; color: #9bd8fa; font-size: 9.5px; font-weight: 700; }
  .chat-message small { display: block; margin-top: 6px; color: rgba(224,238,249,.7); font-size: 8px; text-align: right; }
  .chat-error { margin: 4px 0; padding: 10px 12px; border-radius: 11px; color: #f0b5b5; background: #211217; font-size: 9.5px; }
  .chat-input-zone { position: fixed; z-index: 19; left: 50%; bottom: calc(var(--safe-bottom-flow) + 87px); width: min(calc(100% - 40px),420px); transform: translateX(-50%); }
  .chat-compose { width: 100%; display: flex; align-items: flex-end; gap: 8px; padding: 7px; border-radius: 20px; background: #111b28; box-shadow: 0 20px 45px rgba(0,0,0,.38); }
  .chat-compose textarea { min-height: 42px; max-height: 116px; flex: 1; resize: none; padding: 12px 10px; outline: 0; color: var(--text); background: transparent; font: inherit; font-size: 11px; line-height: 1.4; }
  .chat-compose textarea::placeholder { color: #738296; }
  .chat-compose > button { width: 42px; height: 42px; display: grid; flex: none; place-items: center; border-radius: 12px; color: #06131e; background: #8bd2f7; }

  .purchase-screen { max-width: 480px; margin: auto; padding-top: calc(var(--safe-top-flow) + 28px); padding-bottom: calc(var(--safe-bottom-flow) + 40px); }
  .plan-viewport { position: relative; width: auto; overflow: hidden; margin: 28px -20px 0; }
  .plan-strip { width: 100%; display: flex; gap: 10px; overflow-x: auto; padding: 0 20px 8px; scroll-padding-inline: 20px; scrollbar-width: none; scroll-snap-type: x mandatory; }
  .plan-strip::-webkit-scrollbar { display: none; }
  .plan-arrow { display: none; }
  .plan-card { position: relative; min-width: 0; flex: 0 0 clamp(150px,42vw,188px); min-height: 154px; display: flex; align-items: flex-start; flex-direction: column; padding: 17px; border-radius: 23px; color: var(--text); background: var(--surface); scroll-snap-align: start; text-align: left; transition: background .2s ease, border-color .2s ease, transform .12s ease; }
  .plan-card.active { border-color: rgba(137,211,250,.34); background: linear-gradient(150deg,#152c42,#0b1623 68%); }
  .plan-card > span { font-size: 12px; font-weight: 800; }
  .plan-card em { margin-top: 8px; padding: 5px 7px; border-radius: 8px; color: #a6ddfb; background: rgba(107,191,239,.09); font-size: 8px; font-style: normal; font-weight: 800; }
  .plan-card strong { margin-top: auto; font-size: 25px; line-height: 1; letter-spacing: -.045em; }
  .plan-card strong b { color:#ccecff; font-size:11px; letter-spacing:0; }
  .plan-card small { margin-top: 9px; color: #b3c2d0; font-size: 10.5px; font-weight:700; }
  .plan-card i { position: absolute; top: 14px; right: 14px; width: 24px; height: 24px; display: grid; place-items: center; border-radius: 8px; color: #07131f; background: #91d7fb; }
  .purchase-empty { margin-top: 28px; padding: 24px; border-radius: 22px; color: var(--muted); background: var(--surface); text-align: center; }
  .purchase-config { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 16px; align-items: end; margin-top: 16px; padding: 19px; border-radius: 24px; background: rgba(10,17,27,.9); }
  .plan-summary{grid-template-columns:1fr}.product-switch{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;margin-top:12px;padding:6px;border:1px solid rgba(166,211,244,.12);border-radius:18px;background:rgba(10,17,27,.78)}.product-switch button{min-width:0;min-height:44px;border:0;border-radius:13px;background:transparent;color:#8ca3b8;font:inherit;font-size:12px;font-weight:850;cursor:pointer}.product-switch button.active{background:linear-gradient(135deg,#b8e7ff,#6fc5f3);color:#07131d;box-shadow:0 9px 24px rgba(76,169,221,.18)}.product-switch button:focus-visible{outline:3px solid #9bd9ff;outline-offset:2px}
  .custom-tariff-open{box-sizing:border-box;width:100%;min-height:54px;display:grid;grid-template-columns:28px 1fr 20px;align-items:center;gap:10px;margin-top:10px;padding:0 17px;border:1px solid rgba(123,203,247,.32);border-radius:18px;color:#a9ddfa;background:rgba(19,49,71,.42);font:inherit;font-size:12px;font-weight:900;text-align:left;cursor:pointer}.custom-tariff-open:hover{background:rgba(25,64,91,.55)}.custom-tariff-open:focus-visible{outline:3px solid #9bd9ff;outline-offset:2px}.custom-builder{display:grid;gap:12px;margin-top:20px}.custom-control{padding:17px;border:1px solid rgba(166,211,244,.12);border-radius:22px;background:rgba(10,17,27,.86)}.custom-control header{display:flex;align-items:center;justify-content:space-between;gap:16px}.custom-control header span{color:#d7e7f3;font-size:12px;font-weight:850}.custom-control header strong{color:#9ddcff;font-size:15px}.custom-control>small{display:block;margin-top:11px;color:#8298ab;font-size:9px;line-height:1.45}.custom-options{display:grid;gap:7px;margin-top:14px}.custom-options.periods{grid-template-columns:repeat(4,minmax(0,1fr))}.custom-options.traffic{grid-template-columns:repeat(3,minmax(0,1fr))}.custom-options button{min-width:0;min-height:42px;padding:0 5px;border:1px solid rgba(166,211,244,.1);border-radius:13px;color:#9fb3c4;background:rgba(255,255,255,.025);font:inherit;font-size:10px;font-weight:850}.custom-options button.active{border-color:#79cff8;color:#07131d;background:linear-gradient(135deg,#b8e7ff,#6fc5f3)}.device-stepper{display:grid;grid-template-columns:44px 1fr 44px;align-items:center;gap:12px;margin-top:14px}.device-stepper button{width:44px;height:44px;border:1px solid rgba(166,211,244,.12);border-radius:14px;color:#bde8ff;background:#132637;font-size:22px}.device-stepper button:disabled{opacity:.35}.device-stepper input{width:100%;accent-color:#7bcdf7}.custom-options button:focus-visible,.device-stepper button:focus-visible,.device-stepper input:focus-visible{outline:3px solid #9bd9ff;outline-offset:2px}
  .addons-screen{gap:18px}.addon-block{padding:18px;border:1px solid rgba(166,211,244,.12);border-radius:22px;background:rgba(10,17,27,.86)}.addon-block h2{margin:0 0 14px;font-size:15px}.addon-block>small{display:block;margin-top:10px;color:#8298ab;font-size:9px}.addon-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.addon-grid button{display:flex;align-items:center;justify-content:space-between;min-height:58px;padding:0 15px;border:1px solid rgba(123,203,247,.25);border-radius:16px;color:#eef8ff;background:#102131;font:inherit}.addon-grid button.active{border-color:#83d2fb;background:linear-gradient(135deg,rgba(37,110,144,.72),rgba(15,48,68,.88));box-shadow:inset 0 0 0 1px rgba(139,216,255,.12)}.addon-grid b{font-size:13px}.addon-grid span{color:#91d9ff;font-weight:900}.addon-grid button:disabled{opacity:.55}.addons-screen .device-stepper strong{text-align:center;color:#bce8ff;font-size:22px}
  .purchase-total { margin-top: 16px; padding: 17px; border-radius: 25px; background: linear-gradient(150deg,#10263a,#09131e 68%); }
  .total-row { display: flex; align-items: center; justify-content: space-between; min-height: 34px; color: #d8e3ed; }
  .total-row span { display: flex; align-items: center; gap: 9px; font-size: 10.5px; font-weight: 700; }
  .total-row span :global(.arc-icon) { color: #91d4f8; }
  .total-row small { color: var(--muted); font-size: 9.5px; }
  .purchase-total > button { width: 100%; min-height: 56px; display: flex; align-items: center; justify-content: space-between; margin-top: 13px; padding: 0 18px; border-radius: 17px; color: #06131e; background: linear-gradient(128deg,#b7e8ff,#69bff0); box-shadow: inset 0 1px 0 rgba(255,255,255,.65); }
  .purchase-total > button span { font-size: 12px; font-weight: 800; }
  .purchase-total > button strong { font-size: 16px; }
  .purchase-total > p { margin: 9px 2px 0; color: #7790a6; font-size: 8.5px; text-align: center; }
  .purchase-total > p.purchase-error { color: #f0aaaa; font-size: 9.5px; line-height: 1.45; }
  .purchase-total > button.payment-check { justify-content: center; min-height: 46px; color: #b9e2fb; background: var(--surface-raised); box-shadow: none; }
  .payment-method-backdrop{position:fixed;z-index:80;inset:0;display:grid;place-items:end center;padding:16px;background:rgba(1,6,12,.68);backdrop-filter:blur(12px)}.payment-method-sheet{box-sizing:border-box;width:min(100%,540px);padding:24px;border:1px solid rgba(180,220,250,.1);border-radius:32px;background:linear-gradient(155deg,#101923,#0a111a 68%);box-shadow:0 30px 100px rgba(0,0,0,.55)}.payment-method-sheet header{display:flex;align-items:center;justify-content:space-between}.payment-method-sheet h2{margin:0;color:#fff;font-size:24px;letter-spacing:-.035em}.payment-method-sheet header button{display:grid;place-items:center;width:44px;height:44px;border:0;border-radius:50%;background:rgba(255,255,255,.06);color:#c1cedb;font-size:25px}.payment-options{display:grid;gap:11px;margin:24px 0 18px}.payment-options>button{display:grid;grid-template-columns:52px 1fr 24px;align-items:center;gap:12px;min-height:78px;padding:12px 16px;border:1px solid rgba(174,211,241,.1);border-radius:24px;background:rgba(255,255,255,.025);color:#fff;text-align:left;transition:.2s}.payment-options>button.active{border-color:#83cdf7;background:rgba(105,191,240,.08);box-shadow:inset 0 0 0 1px rgba(131,205,247,.08)}.payment-options>button>i{display:grid;place-items:center;width:48px;height:48px;border-radius:50%;background:rgba(159,213,248,.09);color:#a9dcfb;font-size:14px;font-style:normal;font-weight:900}.payment-options span{display:flex;flex-direction:column;gap:4px}.payment-options b{font-size:16px}.payment-options small,.autorenew small{color:#9cafc0;font-size:10px}.payment-options em{display:grid;place-items:center;width:24px;height:24px;border-radius:50%;color:transparent;font-style:normal;transition:.2s}.payment-options>button.active em{background:#96d8ff;color:#07111b;box-shadow:inset 0 1px rgba(255,255,255,.58),0 6px 18px rgba(91,183,235,.18)}.autorenew{box-sizing:border-box;width:100%;display:flex;align-items:center;gap:12px;min-height:58px;padding:10px 14px;border:1px solid rgba(166,211,244,.13);border-radius:18px;background:rgba(139,196,235,.055);color:#f5f9fd;text-align:left;opacity:1;transition:.2s}.autorenew:hover{background:rgba(139,196,235,.085)}.autorenew>i{display:grid;place-items:center;width:30px;height:30px;border-radius:50%;background:rgba(151,201,237,.12);color:transparent;font-style:normal;transition:.2s}.autorenew>i.checked{background:#96d8ff;color:#07111b;box-shadow:inset 0 1px rgba(255,255,255,.58),0 6px 18px rgba(91,183,235,.16)}.autorenew span{display:flex;flex-direction:column;gap:3px}.autorenew b{font-size:14px}.method-confirm{width:100%;min-height:58px;margin-top:20px;border:0;border-radius:20px;background:linear-gradient(125deg,#b6e7ff,#6bc0ef);color:#07131d;font-size:14px;font-weight:900}.payment-method-sheet>p{margin:14px 12px 0;color:#8297aa;font-size:9px;line-height:1.5;text-align:center}.payment-method-sheet a{color:#9bd9ff}
  .payment-state { display: grid; grid-template-columns: 42px minmax(0,1fr); gap: 12px; align-items: center; margin-top: 13px; padding: 12px; border-radius: 18px; color: #dceaf5; background: rgba(116,194,239,.08); }
  .payment-state.success { background: rgba(93,208,163,.09); }
  .payment-state.canceled { background: rgba(241,131,131,.08); }
  .payment-state.review { background: rgba(240,190,105,.08); }
  .payment-state-icon { width: 42px; height: 42px; display: grid; place-items: center; border-radius: 50%; color: #8fd7fb; background: rgba(128,207,249,.11); }
  .payment-state.success .payment-state-icon { color: #8ce0bd; background: rgba(99,214,169,.12); }
  .payment-state.canceled .payment-state-icon { color: #f0a2a2; background: rgba(240,134,134,.11); }
  .payment-state.review .payment-state-icon { color: #edc680; background: rgba(236,190,106,.11); }
  .payment-state-icon b { font-size: 23px; font-weight: 500; line-height: 1; }
  .payment-state > div strong { display: block; font-size: 11px; }
  .payment-state > div p { margin: 4px 0 0; color: #91a7ba; font-size: 9px; line-height: 1.4; }
  .payment-spinner { width: 18px; height: 18px; border: 2px solid rgba(143,215,251,.2); border-top-color: #8fd7fb; border-radius: 50%; animation: payment-spin .8s linear infinite; }
  @keyframes payment-spin { to { transform: rotate(360deg); } }
  @media (max-width: 360px) {
    .screen { padding-inline: 16px; }
    .home-screen { padding-top: calc(var(--safe-top-flow) + 96px); }
    .days strong { font-size: 54px; }
    .shortcut { padding-inline: 13px; }
    .shortcut img { width: 108px; height: 108px; }
    .stat { padding-inline: 6px; }
    .referral-hero, .support-hero { padding-inline: 19px; }
    .purchase-config { grid-template-columns: 1fr; }
  }
  @media (min-width: 900px) {
    .flow-preview {
      width: calc(100% - 116px);
      min-height: calc(100dvh - 24px);
      margin: 12px 12px 12px 104px;
      overflow: hidden;
      border: 1px solid rgba(186,220,249,.07);
      border-radius: 38px;
      box-shadow: 0 28px 90px -45px rgba(0,0,0,.95);
    }
    .flow-preview::before {
      content: '';
      position: fixed;
      z-index: -3;
      inset: 12px 12px 12px 104px;
      border-radius: 38px;
      background:
        radial-gradient(45% 55% at 0% 78%,rgba(48,129,191,.14),transparent 72%),
        radial-gradient(40% 52% at 100% 25%,rgba(78,166,220,.12),transparent 74%);
      pointer-events: none;
    }
    main { min-height: calc(100dvh - 24px); }
    .screen {
      width: min(100%, 540px);
      min-height: calc(100dvh - 24px);
      margin-inline: auto;
      padding-top: 54px;
      padding-bottom: 52px;
    }
    .home-screen {
      display: flex;
      justify-content: center;
      flex-direction: column;
      padding-top: 48px;
      padding-bottom: 48px;
    }
    .home-screen .brand { margin-bottom: 22px; }
    .home-screen .stats { margin-top: 18px; }
    .home-screen .actions { margin-top: 24px; }
    .home-screen .shortcuts { margin-top: 28px; }
    .shortcut { min-height: 112px; }
    .dock {
      position: fixed;
      z-index: 40;
      top: 0;
      bottom: 0;
      left: 0;
      width: 92px;
      padding: 24px 16px;
      transform: none;
    }
    .desktop-brand {
      width: 60px;
      height: 60px;
      display: grid;
      place-items: center;
    }
    .desktop-brand img {
      width: 28px;
      height: 28px;
      object-fit: contain;
      filter: brightness(0) invert(1);
    }
    .dock nav {
      position: absolute;
      top: 50%;
      left: 16px;
      width: 60px;
      display: flex;
      flex-direction: column;
      gap: 12px;
      padding: 0;
      border: 0;
      background: transparent;
      box-shadow: none;
      transform: translateY(-50%);
      backdrop-filter: none;
    }
    .dock button {
      width: 60px;
      min-height: 60px;
      flex: none;
      border-radius: 19px;
    }
    .dock button.active { flex: none; }
    .purchase-screen { width: min(100%, 980px); display: flex; justify-content: center; flex-direction: column; padding-top: clamp(88px,12vh,150px); padding-bottom: clamp(64px,9vh,120px); }
    .inner-screen { width: min(100%, 620px); }
  }
  .promo-field{box-sizing:border-box;display:grid;grid-template-columns:24px 1fr auto;align-items:center;gap:12px;min-height:58px;margin:4px 0 16px;padding:0 10px 0 16px;border:1px solid rgba(166,211,244,.13);border-radius:18px;background:rgba(139,196,235,.055);color:#a9dcfb}.promo-field input{min-width:0;border:0;outline:0;box-shadow:none;background:transparent;color:#f8fbff;font:inherit;font-weight:700;text-transform:uppercase}.promo-field input::placeholder{color:#9cafc0;text-transform:none}.promo-field:focus-within{color:#e7f7ff}.promo-field button{min-height:38px;padding:0 12px;border:0;border-radius:11px;background:#18334a;color:#bde8ff;font-size:11px;font-weight:850}.promo-field button:disabled{cursor:not-allowed;opacity:.5}.promo-field button:focus-visible{outline:2px solid #9bd9ff;outline-offset:2px}.promo-message{margin:-7px 12px 16px!important;color:#ffb1b6!important;font-size:11px!important;text-align:left!important}.promo-message.success{color:#78e1b4!important}.payment-method-sheet{overflow:hidden}.payment-options>button{cursor:pointer}.method-confirm{box-shadow:inset 0 1px rgba(255,255,255,.5),0 16px 36px rgba(65,158,214,.18)}
  /* Soft-capsule scale pass: larger touch geometry and a distinct ArcVPN silhouette. */
  .home-screen { padding-inline: 16px; }
  .days strong { font-size: 66px; }
  .stats { gap: 8px; }
  .stat {
    min-height: 52px;
    border-radius: 999px;
  }
  .actions { gap: 11px; }
  .actions button {
    min-height: 61px;
    border-radius: 999px;
    font-size: 13px;
  }
  .shortcuts { gap: 10px; }
  .shortcut {
    min-height: 112px;
    border-radius: 30px;
  }
  .shortcut-copy i {
    width: 52px;
    height: 32px;
    border-radius: 999px;
  }
  .flow-preview .dock nav { border-radius: 999px; }
  .dock button,
  .dock button.active { border-radius: 999px; }
  .profile-card,
  .referral-hero,
  .support-hero { border-radius: var(--radius-card); }
  .settings-group,
  .purchase-config,
  .purchase-total,
  .agreement { border-radius: var(--radius-card); }
  .metric-grid article,
  .faq,
  .device-summary,
  .empty-connect { border-radius: var(--radius-inner); }
  .subpage-primary,
  .purchase-total > button,
  .danger-action { border-radius: var(--radius-pill); }
  .content-block,
  .email-form,
  .email-connected,
  .preference-list > button,
  .registered-device { border-radius: var(--radius-inner); }
  .link-switch,
  .referral-link,
  .chat-compose { border-radius: var(--radius-card); }
  .link-switch button,
  .setting-row em.connected,
  .avatar { border-radius: 50%; }
  .link-switch button { border-radius: var(--radius-pill); }
  .referral-link i { border-radius: 50%; }
  .setting-row > i,
  .registered-device > i,
  .email-connected > i {
    border-radius: 50%;
  }
  .desktop-back { position: fixed; z-index: 45; top: calc(var(--safe-top-flow) + 16px); left: 20px; min-height: 46px; display: flex; align-items: center; gap: 8px; padding: 0 16px; border: 1px solid var(--hairline); border-radius: var(--radius-pill); color: #dceaf5; background: rgba(9,17,28,.86); box-shadow: 0 18px 42px -28px rgba(0,0,0,.92); backdrop-filter: blur(20px); font-size: 11px; font-weight: 750; }
  .purchase-back { width: fit-content; min-height: 46px; display: flex; align-items: center; gap: 8px; margin: 0 0 22px; padding: 0 16px; border: 1px solid var(--hairline); border-radius: var(--radius-pill); color: #dceaf5; background: rgba(9,17,28,.86); font-size: 11px; font-weight: 750; }
  .faq {
    min-height: 64px;
    align-items: center;
    padding: 14px 18px;
    border-radius: 32px;
  }
  .faq.open { align-items: flex-start; border-radius: 28px; }
  .faq-number { width: 32px; height: 32px; border-radius: 50%; }
  .faq-copy, .faq > i { padding-top: 0; }
  .faq.open .faq-copy, .faq.open > i { padding-top: 4px; }
  .settings-group h2 {
    padding: 17px 18px 9px;
    color: rgba(255,255,255,.94);
    font-size: 10px;
    font-weight: 800;
    letter-spacing: .12em;
  }

  @media (min-width: 900px) {
    .flow-preview {
      width: 100%;
      min-height: 100dvh;
      margin: 0;
      border: 0;
      border-radius: 0;
      box-shadow: none;
    }
    .flow-preview::before {
      inset: 0;
      border-radius: 0;
      background:
        radial-gradient(52% 68% at -4% 82%,rgba(43,130,198,.25),transparent 68%),
        radial-gradient(44% 62% at 104% 18%,rgba(104,193,239,.2),transparent 70%),
        radial-gradient(34% 32% at 78% 105%,rgba(37,93,163,.15),transparent 72%);
      background-size: 118% 118%;
      animation: edge-breathe 16s ease-in-out infinite alternate;
    }
    main,
    .screen { min-height: 100dvh; }
    .screen {
      width: min(100%, 680px);
      padding-inline: 22px;
      padding-top: 64px;
      padding-bottom: 58px;
    }
    .home-screen {
      width: min(100%, 650px);
      padding-top: 52px;
      padding-bottom: 52px;
    }
    .home-screen .brand { margin-bottom: 26px; }
    .brand img { width: 25px; height: 24px; }
    .brand span { font-size: 20px; }
    .eyebrow { font-size: 10px; }
    .days strong { font-size: 82px; }
    .days span { font-size: 16px; }
    .expires { font-size: 12px; }
    .home-screen .stats { margin-top: 22px; }
    .stat {
      min-height: 58px;
      padding-inline: 13px;
    }
    .stat b { font-size: 14px; }
    .stat small { font-size: 9px; }
    .home-screen .actions { margin-top: 28px; }
    .actions button {
      min-height: 68px;
      font-size: 16px;
    }
    .home-screen .shortcuts { margin-top: 32px; }
    .shortcut {
      min-height: 140px;
      padding: 18px 20px;
      border-radius: var(--radius-card);
    }
    .shortcut-copy b { font-size: 16px; }
    .shortcut-copy i {
      width: 58px;
      height: 36px;
      margin-top: 12px;
    }
    .shortcut img {
      right: -8px;
      bottom: -20px;
      width: 148px;
      height: 148px;
    }
    .dock {
      width: 126px;
      padding: 28px 0;
    }
    .desktop-brand {
      width: 86px;
      height: 86px;
      margin-left: 28px;
    }
    .desktop-brand img { width: 38px; height: 38px; }
    .flow-preview .dock nav {
      left: 28px;
      width: 86px;
      gap: 5px;
      padding: 7px;
      border: 1px solid rgba(163,207,248,.14);
      border-radius: var(--radius-pill);
      background: rgba(7,14,24,.78);
      box-shadow:
        0 24px 70px -28px rgba(0,0,0,.92),
        inset 0 1px 0 rgba(255,255,255,.045);
      backdrop-filter: blur(24px);
    }
    .dock button {
      width: 70px;
      min-height: 70px;
      color: #8fa3b8;
      background: transparent;
      box-shadow: none;
      backdrop-filter: none;
    }
    .dock button.active {
      background: linear-gradient(145deg,#bceaff,#65bff2);
      box-shadow:
        inset 0 1px 0 rgba(255,255,255,.7),
        0 18px 38px -20px rgba(79,177,237,.78);
    }
    .dock button :global(.arc-icon) { width: 32px; height: 32px; }
    .desktop-back {
      position: fixed;
      z-index: 45;
      top: 44px;
      left: 142px;
      min-height: 48px;
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 0 18px;
      border: 1px solid var(--hairline);
      border-radius: var(--radius-pill);
      color: #dceaf5;
      background: rgba(9,17,28,.76);
      box-shadow: 0 18px 42px -28px rgba(0,0,0,.92);
      backdrop-filter: blur(20px);
      font-size: 12px;
      font-weight: 750;
    }
    .purchase-back {
      width: fit-content;
      min-height: 46px;
      display: flex;
      align-items: center;
      gap: 8px;
      margin: 0 0 30px 8px;
      padding: 0 17px;
      border: 1px solid var(--hairline);
      border-radius: var(--radius-pill);
      color: #dceaf5;
      background: rgba(9,17,28,.76);
      font-size: 12px;
      font-weight: 750;
      cursor: pointer;
    }
    .purchase-back:hover { background: rgba(18,32,49,.92); }
    .purchase-back:focus-visible { outline: 3px solid #9bd9ff; outline-offset: 3px; }
    .chat-screen {
      width: min(100%, 820px);
      min-height: 100dvh;
      display: grid;
      grid-template-rows: auto minmax(0,1fr) auto;
      padding-top: 54px;
      padding-bottom: 32px;
    }
    .chat-screen .chat-head h1 { font-size: 30px; }
    .chat-screen .support-chat {
      min-height: 0;
      overflow-y: auto;
      padding: 24px 0 20px;
      scrollbar-width: thin;
    }
    .chat-screen .chat-input-zone {
      position: static;
      width: 100%;
      transform: none;
    }
    .chat-screen .chat-quick button {
      min-height: 40px;
      padding-inline: 16px;
      border-radius: var(--radius-pill);
      font-size: 10px;
    }
    .chat-screen .chat-compose {
      min-height: 62px;
      border-radius: 26px;
    }
    .chat-screen .chat-compose > button {
      width: 48px;
      height: 48px;
      border-radius: 18px;
    }
    .purchase-screen { width: min(100%, 1040px); }
    .inner-screen { width: min(100%, 700px); }
    .aurora-blob {
      opacity: .27;
      filter: blur(108px);
    }
    .blob-one { left: -28%; max-width: 560px; }
    .blob-two { right: -30%; max-width: 620px; opacity: .22; }
    .blob-three { max-width: 680px; opacity: .18; }
  }
  @keyframes edge-breathe {
    0% { background-position: 0% 0%,100% 0%,70% 100%; filter: saturate(.9); }
    50% { background-position: 7% 12%,93% 9%,54% 94%; filter: saturate(1.08); }
    100% { background-position: -5% 24%,105% 18%,84% 88%; filter: saturate(.96); }
  }
  /* Edge-only aurora: soft radial light without blurred DOM rectangles. */
  .aurora { display: none; }
  .flow-preview::before {
    content: '';
    position: fixed;
    z-index: 0;
    inset: -5%;
    border-radius: 0;
    pointer-events: none;
    background-image:
      radial-gradient(ellipse at center,rgba(119,207,250,.48) 0%,rgba(57,139,205,.24) 38%,transparent 72%),
      radial-gradient(ellipse at center,rgba(75,174,235,.5) 0%,rgba(43,111,185,.23) 40%,transparent 72%),
      radial-gradient(ellipse at center,rgba(104,197,243,.46) 0%,rgba(49,130,201,.22) 39%,transparent 72%),
      radial-gradient(ellipse at center,rgba(64,151,220,.47) 0%,rgba(38,98,172,.22) 40%,transparent 72%);
    background-repeat: no-repeat;
    background-size: 52% 56%,52% 56%,52% 56%,52% 56%;
    animation: arc-edge-flow 24s linear infinite;
    will-change: background-position;
  }
  .flow-preview::after {
    content: '';
    position: fixed;
    z-index: 1;
    inset: 0;
    pointer-events: none;
    background: radial-gradient(ellipse 61% 69% at 50% 47%,rgba(3,7,14,.995) 0 42%,rgba(3,7,14,.94) 57%,rgba(3,7,14,.28) 79%,transparent 100%);
  }
  @keyframes arc-edge-flow {
    0% {
      background-position: -24% -22%,90% -18%,112% 96%,4% 112%;
    }
    25% {
      background-position: 22% -24%,112% 20%,78% 112%,-22% 76%;
    }
    50% {
      background-position: 82% -20%,110% 76%,22% 112%,-24% 22%;
    }
    75% {
      background-position: 108% 20%,76% 112%,-20% 82%,18% -24%;
    }
    100% {
      background-position: -24% -22%,90% -18%,112% 96%,4% 112%;
    }
  }
  /* One moving selection capsule, instead of two unrelated active buttons. */
  .link-switch {
    position: relative;
    isolation: isolate;
    overflow: hidden;
    border-radius: var(--radius-pill);
  }
  .link-switch::before {
    content: '';
    position: absolute;
    z-index: 0;
    top: 4px;
    bottom: 4px;
    left: 4px;
    width: calc(50% - 6px);
    border-radius: var(--radius-pill);
    background: linear-gradient(135deg,#b5e5ff,#70c2ef);
    box-shadow: inset 0 1px 0 rgba(255,255,255,.62);
    transition: transform .34s cubic-bezier(.22,1,.36,1);
  }
  .link-switch.telegram::before { transform: translateX(calc(100% + 4px)); }
  .link-switch button {
    position: relative;
    z-index: 1;
    background: transparent !important;
    box-shadow: none !important;
    transition: color .25s ease;
  }
  .link-switch button.active { color: #07131f; }
  .faq-number {
    border-radius: 50%;
  }
  .avatar,
  .setting-row em.connected {
    border-radius: 50%;
  }

  @media (hover: hover) and (pointer: fine) {
    .actions button,
    .shortcut,
    .faq,
    .setting-row,
    .metric-grid article,
    .referral-link,
    .desktop-back,
    .dock button {
      transition: transform .2s ease, background-color .2s ease, color .2s ease, border-color .2s ease, box-shadow .2s ease;
    }
    .actions button:hover,
    .shortcut:hover,
    .metric-grid article:hover {
      transform: translateY(-2px);
    }
    .faq:hover,
    .setting-row:hover,
    .referral-link:hover {
      background-color: rgba(17,31,48,.92);
    }
    .dock button:not(.active):hover {
      color: #d8e8f5;
      background: rgba(117,190,234,.09);
    }
    .desktop-back:hover {
      transform: translateX(-2px);
      background: rgba(18,32,49,.92);
    }
  }

  @media (min-width: 900px) {
    .desktop-back {
      top: 54px;
      left: max(142px,calc(50% - 328px));
    }
    .plan-strip {
      padding-inline: 72px;
      scroll-padding-inline: 72px;
    }
    .plan-arrow {
      position: absolute;
      z-index: 4;
      top: 50%;
      width: 48px;
      height: 48px;
      display: grid;
      place-items: center;
      border: 1px solid rgba(175,218,248,.12);
      border-radius: 50%;
      color: #dcebf6;
      background: rgba(10,19,31,.9);
      box-shadow: 0 16px 34px -22px rgba(0,0,0,.95);
      transform: translateY(-55%);
      backdrop-filter: blur(18px);
      transition: color .2s ease, background .2s ease, transform .2s ease, opacity .2s ease;
    }
    .plan-arrow.previous { left: 12px; }
    .plan-arrow.next { right: 12px; }
    .plan-arrow:disabled { opacity: .28; }
    .plan-arrow:not(:disabled):hover {
      color: #07131f;
      background: #92d6fa;
      transform: translateY(-55%) scale(1.05);
    }
  }
  @media (min-width: 1400px) {
    main .screen {
      zoom: 1.1;
      min-height: calc(100dvh / 1.1);
    }
    .flow-preview .dock nav {
      width: 92px;
      padding: 8px;
    }
    .dock button {
      width: 76px;
      min-height: 76px;
    }
  }
  @media (min-width: 900px) {
    .payment-method-backdrop { place-items: center; }
    .payment-method-sheet { padding: 30px; }
  }
  @media (prefers-reduced-motion: reduce) {
    .referral-gift-art { animation: none !important; }
    .aurora-blob, .flow-preview::before { animation: none; }
    button:active { transform: none; }
  }
  /* Referral: one clear story, from reward to the link. */
  .referral-hero { min-height: 320px; display: flex; align-items: center; flex-direction: column; justify-content: flex-end; overflow: visible; padding: 0 20px 22px; background: radial-gradient(circle at 50% 33%,rgba(50,145,204,.18),transparent 48%); text-align: center; }
  .referral-hero img.referral-gift-art { position: absolute; top: -8px; right: 50%; bottom: auto; width: 265px; height: 265px; object-fit: contain; transform: translateX(50%); filter: drop-shadow(0 24px 26px rgba(0,0,0,.42)) drop-shadow(0 0 24px rgba(75,171,232,.22)); }
  @keyframes referralFloat { 0%,100% { transform: translate3d(50%,3px,0) rotate(-1deg); } 50% { transform: translate3d(50%,-9px,0) rotate(1.5deg); } }
  .referral-copy { position: relative; z-index: 2; width: 100%; }
  .referral-copy p { max-width: 330px; margin: 8px auto 0; color: #b4c3d1; font-size: 11px; font-weight: 650; line-height: 1.5; }
  .content-block { padding: 18px; border: 1px solid var(--hairline); border-radius: 24px; background: var(--surface); }
  .content-block .referral-link { background: var(--surface-raised); }

  /* Connection: a page flow, not an overlay. */
  .connect-page { width: min(100%,760px); min-height: 100dvh; margin: 0 auto; padding-top: calc(var(--safe-top-flow) + 28px); padding-bottom: 50px; }
  .connect-page-head { position: relative; display: flex; align-items: flex-start; justify-content: center; min-height: 72px; text-align: center; }
  .connect-page-head > button { position: absolute; top: 0; left: 0; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; gap: 7px; border: 1px solid var(--hairline); border-radius: 50%; color: #dbeaf5; background: var(--surface-raised); font-size: 11px; font-weight: 750; }
  .connect-page-head > button span { display: none; }
  .connect-page-head > div { min-width: 0; width: 100%; padding: 2px 52px 0; }
  .connect-page-head h1 { margin: 0; font-size: 28px; letter-spacing: -.045em; }
  .connect-page-head p { margin: 7px 0 0; color: var(--muted); font-size: 11px; line-height: 1.45; }
  .connect-sub-link { width: 100%; min-height: 62px; display: flex; align-items: center; justify-content: space-between; gap: 15px; margin-top: 24px; padding: 0 18px; border: 1px solid var(--hairline); border-radius: 20px; color: #5dc7f2; background: linear-gradient(135deg,rgba(17,49,59,.86),rgba(12,26,34,.9)); }
  .connect-sub-link span { overflow: hidden; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
  .connect-reserve { display: grid; gap: 7px; margin-top: 10px; padding: 0 4px; }
  .connect-reserve > span { color: var(--muted); font-size: 11px; font-weight: 700; }
  .connect-reserve button { width: fit-content; display: inline-flex; align-items: center; gap: 7px; color: #8ecaf0; font-size: 12px; font-weight: 750; text-align: left; }
  .connect-reserve button:focus-visible { outline: 2px solid #8ecaf0; outline-offset: 4px; border-radius: 4px; }
  .connect-reserve small { color: var(--muted); font-size: 10px; line-height: 1.4; }
  .connect-section-title { margin: 27px 0 12px; color: var(--muted); font-size: 12px; font-weight: 600; }
  .connect-device-grid { display: grid; grid-template-columns: 1fr; gap: 9px; }
  .connect-device-grid button { min-height: 76px; display: flex; align-items: center; gap: 13px; padding: 12px 15px; border: 1px solid var(--hairline); border-radius: 22px; color: #fff; background: var(--surface); text-align: left; }
  .connect-device-grid button > i { width: 44px; height: 44px; display: grid; flex: none; place-items: center; border-radius: 14px; color: #e5f4fd; background: #142536; }
  .linux-device-icon { width: 28px; height: 28px; object-fit: contain; filter: brightness(0) invert(1); }
  .connect-device-grid button > span { min-width: 0; display: flex; flex: 1; flex-direction: column; }
  .connect-device-grid b { font-size: 13px; }
  .connect-device-grid small { margin-top: 4px; color: #92a3b3; font-size: 9.5px; }
  .connect-device-grid button > :global(.arc-icon) { color: #8fa2b4; }
  .connect-app-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 28px; }
  .connect-app-grid button { position: relative; min-width: 0; height: 310px; overflow: hidden; border: 1px solid var(--hairline); border-radius: 28px; color: #fff; background: linear-gradient(160deg,#171c21,#0c0f13); }
  .connect-app-grid button.active { border-color: #60c8ef; background: linear-gradient(160deg,rgba(30,92,102,.82),#10181c 70%); box-shadow: inset 0 0 0 1px rgba(84,201,237,.18),0 20px 50px -36px rgba(65,185,229,.9); }
  .connect-app-grid button > span { position: absolute; z-index: 3; top: 15px; left: 0; width: 100%; font-size: 20px; font-weight: 900; line-height: 1; letter-spacing: -.025em; }
  .connect-app-grid img { position: absolute; left: 50%; bottom: 40px; width: 138px; max-width: none; object-fit: contain; transform: translateX(-50%); }
  .connect-app-grid em { position: absolute; z-index: 2; right: 12px; bottom: 12px; left: 12px; min-height: 38px; display: grid; place-items: center; border: 1px solid rgba(255,255,255,.32); border-radius: 15px; background: rgba(11,18,23,.68); font-size: 9px; font-style: normal; font-weight: 800; backdrop-filter: blur(12px); }
  .connect-main-action, .connect-secondary-action { width: 100%; min-height: 58px; display: flex; align-items: center; justify-content: center; gap: 9px; margin-top: 16px; border-radius: 19px; font-size: 12px; font-weight: 850; }
  .connect-main-action { color: #07131d; background: linear-gradient(135deg,#b6e7ff,#6bc1ef); }
  .connect-secondary-action { margin-top: 10px; color: #e8f3fa; background: var(--surface-raised); }
  .connect-finish-card { display: flex; align-items: center; gap: 8px; margin-top: 28px; overflow: hidden; border: 1px solid var(--hairline); border-radius: 28px; background: linear-gradient(145deg,#132536,#0a111b); }
  .connect-finish-card img { width: 148px; height: 210px; flex: none; object-fit: cover; object-position: top center; }
  .connect-finish-card > div { padding: 18px 16px 18px 0; }
  .connect-finish-card span { color: #7bcaf4; font-size: 9px; font-weight: 850; letter-spacing: .12em; text-transform: uppercase; }
  .connect-finish-card h2 { margin: 7px 0; font-size: 20px; }
  .connect-finish-card p { margin: 0; color: var(--muted); font-size: 10.5px; line-height: 1.55; }
  .connect-safety { display: flex; align-items: flex-start; gap: 8px; margin: 13px 5px 0; color: var(--muted); font-size: 9.5px; line-height: 1.45; }
  .connect-safety :global(.arc-icon) { flex: none; color: #74d2a4; }
  .connect-page .empty-connect { margin-top: 28px; }

  @media (min-width: 520px) {
    .connect-device-grid { grid-template-columns: 1fr 1fr; }
  }
  @media (min-width: 768px) {
    .connect-page { display: flex; flex-direction: column; justify-content: center; padding-top: 80px; padding-bottom: 80px; }
    .connect-page-head > button { width: auto; padding: 0 15px; border-radius: var(--radius-pill); }
    .connect-page-head > button span { display: inline; }
    .connect-app-grid button { height: 360px; }
    .connect-app-grid img { bottom: 34px; width: 180px; }
  }
  @media (max-width: 767px) {
    .desktop-back.telegram-mobile-hidden, .purchase-back.telegram-mobile-hidden, .connect-page-head > button.telegram-mobile-hidden { display: none; }
  }
  .flow-preview.login-mode{background:radial-gradient(95% 48% at 50% -10%,rgba(23,65,116,.17),transparent 68%),radial-gradient(80% 42% at 15% 108%,rgba(26,88,145,.12),transparent 72%),#02050b}
  .login-screen{position:relative;width:100%;max-width:none;display:grid;place-items:center;isolation:isolate;overflow:hidden;margin:0;padding:70px 24px!important;background:transparent;backdrop-filter:none}
  .login-inner{width:min(100%,410px);display:flex;align-items:center;flex-direction:column}
  .login-brand{display:flex;align-items:center;gap:11px;margin-bottom:28px;color:#f4f6f8;font-size:16px;font-weight:750;letter-spacing:-.025em}
  .login-mark{width:48px;height:48px;display:grid;place-items:center}
  .login-mark img{width:27px;height:27px;object-fit:contain;filter:brightness(0) invert(1)}
  .login-copy h1{font-size:34px;font-weight:630;line-height:1.06;letter-spacing:-.05em}
  .login-copy>span{max-width:380px;margin-top:12px;color:#8f98a4;font-size:11px;line-height:1.6}
  .login-screen .login-form{width:100%;gap:10px;margin-top:28px;padding:0;border:0;background:transparent}
  .login-screen .login-form label span{padding-left:2px;color:#9ba6b3;font-size:9px}
  .login-screen .login-form input{min-height:50px;border:1px solid rgba(207,228,245,.1);border-radius:14px;color:#f4f7fa;background:rgba(7,10,14,.3);box-shadow:inset 0 1px 0 rgba(255,255,255,.02)}
  .login-screen .login-form input:focus{border-color:rgba(130,207,250,.5);box-shadow:0 0 0 3px rgba(95,185,236,.1)}
  .login-screen .login-form>button{min-height:50px;margin-top:2px;border-radius:14px;color:#090d12;background:#f4f7fa;font-size:11px;box-shadow:0 12px 34px rgba(0,0,0,.25)}
  .login-screen .login-form>button:hover:not(:disabled){background:#dfe2e4}
  .login-screen .login-form>button:disabled{color:#65707a;background:#25292e;cursor:not-allowed}
  .login-screen .login-divider{width:100%;margin:22px 0 0;color:#6f7985;font-size:9px}
  .login-screen .telegram-login{width:100%;min-height:50px;margin-top:16px;border:1px solid rgba(207,228,245,.12);border-radius:14px;color:#e9f5fc;background:rgba(6,9,14,.24);box-shadow:none}
  .login-screen .telegram-login:hover{border-color:rgba(122,202,247,.48);background:rgba(87,173,225,.08);filter:none}
  .login-screen .telegram-login-state{width:100%;margin-top:16px}
  .login-screen .form-message{width:100%;margin:10px 2px 0;text-align:left}
  .login-screen .login-help{max-width:370px;margin:18px auto 0;color:#6f7984;text-align:center;font-size:9px;line-height:1.55}
  @media(min-width:900px){.login-screen{min-height:calc(100dvh - 64px)!important;width:calc(100% - 64px)!important;margin:32px!important;border-radius:34px}}
  @media(max-width:700px){.login-screen{min-height:100dvh;padding:72px 20px 48px!important}.login-copy h1{font-size:32px}.login-copy>span{font-size:10.5px}}
  .pay-symbol{width:28px;height:28px}.pay-symbol.sbp{width:24px;height:30px;object-fit:contain}.pay-symbol.card{fill:none;stroke:#f1f7fb;stroke-width:2;stroke-linecap:round}

  /* Local refinement: preserve the cabinet, give each task its space. */
  .screen.purchase-screen { width:min(100%,640px); max-width:640px; min-height:100dvh; margin-inline:auto; padding-top:calc(var(--safe-top-flow) + 18px); padding-bottom:calc(32px + var(--safe-bottom-flow)); }
  .purchase-toolbar { position:relative; display:flex; align-items:center; justify-content:center; min-height:44px; padding-inline:48px; margin-bottom:22px; text-align:center; }
  .purchase-toolbar h1 { min-width:0; margin:0; font-size:22px; font-weight:700; letter-spacing:-.035em; }
  .purchase-toolbar .purchase-back { position:absolute; left:0; top:0; width:44px; height:44px; min-height:44px; justify-content:center; margin:0; padding:0; border-radius:50%; background:var(--surface); }
  .purchase-screen .product-switch { margin:0; gap:4px; padding:4px; border-radius:18px; background:var(--surface); }
  .product-switch button { font-size:14px; transition:background .22s ease,color .22s ease; }
  .purchase-screen .plan-viewport { margin-top:20px; }
  .purchase-screen .plan-card { min-height:152px; border-radius:22px; }
  .purchase-screen .plan-card > span { font-size:14px; }
  .purchase-screen .plan-card > strong { font-size:25px; }
  .purchase-screen .plan-card > strong b { font-size:12px; }
  .purchase-screen .plan-card > small { font-size:12px; line-height:1.45; }
  .purchase-screen .plan-card > em { font-size:11px; }
  .custom-control header > span { font-size:14px; }
  .custom-control > small,.addon-block > small { font-size:13px; line-height:1.6; }
  .custom-options button { font-size:14px; }
  .screen.addons-screen { display:flex; flex-direction:column; gap:16px; }
  .addons-screen .purchase-total { margin-top:4px; }
  .purchase-screen .plan-summary { margin-top:12px; padding:16px 2px; border:0; border-radius:0; background:none; }
  .plan-composition { display:grid; gap:10px; margin:0; }
  .plan-composition > div { display:flex; justify-content:space-between; align-items:baseline; gap:16px; }
  .plan-composition dt { color:#c2ccd9; font-size:14px; line-height:1.5; }
  .plan-composition dd { margin:0; color:var(--text); font-size:15px; font-weight:650; }
  .purchase-utilities { display:grid; gap:8px; margin-top:4px; }
  .purchase-utilities .custom-tariff-open { min-height:52px; margin:0; padding:0 16px; border:0; border-radius:18px; background:var(--surface); box-shadow:none; color:var(--text); font-size:14px; }
  .purchase-utilities .custom-tariff-open > :global(.arc-icon):first-child { color:#90c8e9; }
  .purchase-utilities .custom-tariff-open:hover { color:var(--text); background:var(--surface-raised); }
  .purchase-screen .purchase-total { position:static; width:100%; margin:22px 0 0; padding:0; border:0; border-radius:0; background:transparent; box-shadow:none; transform:none; }
  .purchase-total .total-row { min-height:20px; margin:0; }
  .purchase-total .total-row span { font-size:14px; }
  .purchase-total .total-row small { font-size:13px; color:var(--muted); }
  .purchase-total > button { margin-top:0; min-height:56px; border-radius:999px; }
  .purchase-total > button span { font-size:14px; }
  .purchase-total .total-row + button { margin-top:12px; }
  .purchase-total > button:disabled { opacity:.5; cursor:not-allowed; }
  .payment-method-sheet { max-height:calc(100dvh - 32px - var(--safe-top-flow) - var(--safe-bottom-flow)); overflow-y:auto; overscroll-behavior:contain; }
  .custom-builder { margin-top:4px; }

  .referral-screen { margin-inline:auto; padding-top:calc(var(--safe-top-flow) + 24px); }
  .referral-screen .referral-hero { min-height:0; display:flex; align-items:center; flex-direction:column; gap:8px; margin:0 0 20px; padding:0; border:0; border-radius:0; background:transparent; overflow:visible; text-align:center; }
  .referral-art { position:relative; display:grid; place-items:center; width:100%; isolation:isolate; }
  .referral-art::before { content:''; position:absolute; z-index:-1; width:min(100%,360px); height:280px; background:radial-gradient(ellipse,rgba(52,149,222,.2),rgba(31,96,173,.08) 45%,transparent 72%); filter:blur(22px); pointer-events:none; }
  .referral-screen .referral-copy { order:0; flex:none; min-width:0; max-width:none; width:100%; }
  .referral-copy h1 { margin:0 0 10px; font-size:26px; line-height:1.08; letter-spacing:-.04em; }
  .referral-screen .referral-copy p { margin:0 auto; max-width:420px; font-size:14px; font-weight:500; line-height:1.6; }
  .referral-screen img.referral-gift-art { position:static; flex:none; width:265px; height:230px; filter:drop-shadow(0 18px 24px rgba(0,0,0,.36)); animation:gift-levitate 6s ease-in-out infinite; }
  @keyframes gift-levitate { 0%,100% { transform:translateY(2px) rotate(-.6deg); } 50% { transform:translateY(-6px) rotate(.6deg); } }
  .referral-screen .content-block { margin:0; border-radius:24px; background:var(--surface); }
  .referral-screen .block-title span { font-size:15px; }
  .referral-screen .block-title small { font-size:13px; }
  .referral-screen .link-switch { margin-top:18px; }
  .referral-screen .referral-link { min-height:54px; font-size:14px; }
  .referral-screen .referral-link span { font-size:13px; }
  .referral-screen .link-switch button { font-size:13px; }
  .referral-screen .qr-referral { min-height:44px; font-size:14px; }
  .referral-screen .invite-referral { background:#98d9ff; color:#07111b; font-weight:800; }
  .referral-screen .invite-referral:focus-visible { outline:2px solid #fff; outline-offset:2px; }
  .referral-screen .metric-grid { margin:0 0 18px; }
  .referral-screen .metric-grid article { padding:14px 18px; background:var(--surface); border-radius:20px; }
  .referral-screen .metric-grid span,.referral-screen .metric-grid small { font-size:13px; }

  .screen.chat-screen { width:min(100%,820px); height:100dvh; min-height:0; display:grid; grid-template-columns:minmax(0,1fr); grid-template-rows:auto minmax(0,1fr) auto; gap:0; padding:calc(var(--safe-top-flow) + 12px) 20px calc(var(--safe-bottom-flow) + 12px); zoom:1; }
  .chat-toolbar { position:relative; display:grid; align-items:center; grid-template-columns:minmax(0,1fr); min-height:64px; padding:0 48px 12px; border:0; text-align:center; }
  .chat-toolbar > button { position:absolute; top:0; left:0; width:44px; height:44px; display:grid; place-items:center; border-radius:50%; background:var(--surface); color:var(--text); }
  .chat-toolbar h1 { margin:0; font-size:16px; letter-spacing:-.02em; }
  .chat-toolbar p { margin:4px 0 0; font-size:13px; color:var(--muted); }
  .chat-screen .support-chat { min-height:0; overflow-y:auto; overscroll-behavior:contain; gap:12px; padding:24px 0; scrollbar-width:thin; scrollbar-color:#304758 transparent; }
  .chat-screen .chat-day { margin:8px 0; font-size:12px; }
  .chat-screen .chat-day span { background:transparent; }
  .chat-screen .chat-message { max-width:86%; padding:13px 16px 10px; border:0; border-radius:18px 18px 18px 5px; background:#142330; }
  .chat-screen .chat-message.mine { border-radius:18px 18px 5px 18px; background:#214b66; }
  .chat-screen .chat-message p { font-size:14px; line-height:1.55; }
  .chat-screen .chat-message > b { font-size:12px; margin-bottom:6px; }
  .chat-screen .chat-message small { font-size:11px; }
  .chat-guide { display:inline-block; margin-top:7px; color:#9bd8fa; font-size:13px; text-underline-offset:3px; }
  .chat-manager { align-self:flex-start; margin-top:-5px; max-width:100%; color:#bdd0de; font-size:13px; }
  .chat-manager button, .chat-manager span { display:inline-flex; align-items:center; gap:8px; min-height:44px; padding:0 8px; }
  .chat-manager button { border:0; border-radius:8px; background:transparent; color:#a4bdce; font:inherit; font-weight:500; }
  .chat-manager button:hover:not(:disabled) { background:#1a3041; }
  .chat-manager button:focus-visible, .chat-guide:focus-visible { outline:2px solid #9bd8fa; outline-offset:3px; }
  .chat-manager button:disabled { opacity:.65; }
  .chat-manager p { margin:4px 0 0; color:#ffd8da; }
  .chat-empty { display:flex; align-items:center; justify-content:center; flex:1; flex-direction:column; gap:12px; padding:40px 0; text-align:center; color:#9bd9fb; }
  .chat-empty h2 { margin:0; font-size:21px; color:var(--text); }
  .chat-empty p,.chat-placeholder { margin:0; color:var(--muted); font-size:13px; line-height:1.7; }
  .chat-error p { margin:0 0 8px; font-size:12px; }
  .chat-error button { min-height:44px; padding:0 14px; border-radius:12px; background:#392632; color:#ffd8da; }
  .chat-screen .chat-input-zone { position:static; min-width:0; width:100%; transform:none; padding-top:12px; border:0; }
  .chat-topic-trigger { display:inline-flex; align-items:center; gap:8px; min-height:44px; margin-bottom:8px; padding:0 14px; border:0; border-radius:14px; color:#bdcfdd; background:var(--surface-raised); font-size:14px; font-weight:650; }
  .chat-topic-trigger:hover { border-color:#456478; color:#e1f2fd; }
  .support-topic-backdrop { position:fixed; z-index:80; inset:0; background:rgba(0,4,10,.6); backdrop-filter:blur(5px); }
  .support-topic-panel { position:fixed; z-index:81; width:min(428px,calc(100vw - 32px)); overflow-y:auto; padding:18px; border:0; border-radius:22px; background:#101a27; box-shadow:0 24px 80px rgba(0,0,0,.55); }
  .support-topic-panel header { display:flex; align-items:flex-start; justify-content:space-between; gap:12px; padding-bottom:12px; }
  .support-topic-panel h2 { margin:0; font-size:18px; letter-spacing:-.025em; }
  .support-topic-panel header p { margin:5px 0 0; color:#adb8c7; font-size:14px; line-height:1.5; }
  .support-topic-panel header > button { display:grid; place-items:center; flex:none; width:44px; height:44px; margin:-8px -8px 0 0; border:0; border-radius:12px; color:#b9cbd9; background:transparent; }
  .support-topic-list { display:grid; gap:4px; }
  .support-topic-list button { display:flex; align-items:center; justify-content:space-between; gap:16px; width:100%; min-height:68px; padding:12px; border:0; border-radius:14px; color:#e0edf7; text-align:left; background:transparent; }
  .support-topic-list button:hover { color:#b6e7ff; background:#182938; }
  .support-topic-list button span { display:grid; gap:4px; }
  .support-topic-list b { font-size:14px; font-weight:650; }
  .support-topic-list small { color:#adb8c7; font-size:13px; line-height:1.4; }
  .chat-screen .chat-quick button { min-height:44px; padding-inline:14px; border-radius:14px; font-size:11px; background:var(--surface); backdrop-filter:none; }
  .chat-screen .chat-compose { display:grid; grid-template-columns:minmax(0,1fr) 44px; align-items:end; gap:8px; min-height:62px; padding:8px; overflow:hidden; border-radius:28px; background:var(--surface-raised); box-shadow:none; }
  .chat-screen .chat-compose:focus-within { border-color:#83c7ee; box-shadow:0 0 0 2px rgba(131,199,238,.12); }
  .chat-screen .chat-compose textarea { min-width:0; min-height:44px; max-height:220px; font-size:15px; line-height:1.5; padding:10px 8px; scrollbar-width:thin; scrollbar-color:#304758 transparent; }
  .chat-screen .chat-compose > button { width:44px; height:44px; min-height:44px; align-self:end; border-radius:50%; }
  .flow-preview button.system-back { width:44px; height:44px; min-height:44px; flex:none; display:grid; place-items:center; gap:0; padding:0; border:1px solid var(--hairline); border-radius:50%; color:var(--text); background:var(--surface); box-shadow:none; backdrop-filter:none; }
  .flow-preview button.system-back:hover { background:var(--surface-raised); }
  .copy-toast { position:fixed; z-index:100; left:50%; bottom:calc(var(--safe-bottom-flow) + 98px); transform:translateX(-50%); display:flex; align-items:center; gap:10px; width:max-content; max-width:calc(100% - 40px); padding:12px 16px; border:1px solid rgba(177,220,246,.18); border-radius:18px; color:var(--text); background:#132331; box-shadow:0 12px 32px #0005; font-size:14px; line-height:1.4; }
  .copy-toast i { display:grid; place-items:center; flex:none; width:28px; height:28px; border-radius:50%; background:#254d61; color:#b9e8ff; }
  .copy-toast.without-dock { bottom:calc(var(--safe-bottom-flow) + 20px); }
  .flow-preview button { transition:transform .22s cubic-bezier(.22,1,.36,1),background-color .22s,border-color .22s,box-shadow .22s,color .22s; }
  .plan-card { transition:transform .25s cubic-bezier(.22,1,.36,1),background .25s,border-color .25s,box-shadow .25s; }
  .plan-card.active { transform:translateY(-3px); }
  .dock-selection { position:absolute; z-index:0; top:0; left:0; width:var(--selection-width,0px); height:var(--selection-height,0px); transform:translate3d(var(--selection-x,0px),var(--selection-y,0px),0); border-radius:999px; pointer-events:none; opacity:0; background:linear-gradient(135deg,#b4e5ff,#64bdf0); box-shadow:inset 0 1px 0 rgba(255,255,255,.66),0 9px 26px -15px rgba(82,180,240,.9); }
  .dock nav.selection-ready .dock-selection { opacity:1; transition:transform .5s cubic-bezier(.3,1.35,.5,1),width .5s cubic-bezier(.3,1.35,.5,1),height .5s cubic-bezier(.3,1.35,.5,1); }
  .flow-preview .dock nav > button { position:relative; z-index:1; transition:flex .32s cubic-bezier(.22,1,.36,1),color .2s ease,background-color .2s ease,transform .12s ease; }
  .flow-preview .dock nav > button.active { background:transparent; box-shadow:none; }
  @media (prefers-reduced-motion:reduce) { .dock nav.selection-ready .dock-selection { transition:none; } }
  .dock button.active :global(.arc-icon) { animation:nav-select .55s cubic-bezier(.3,1.8,.5,1); }
  @keyframes nav-select { 0% { transform:scale(1); } 35% { transform:translateY(-3px) scale(1.3); } 100% { transform:scale(1); } }
  .payment-options small,.autorenew small { font-size:13px; line-height:1.5; }
  .payment-method-sheet > p { font-size:12px; line-height:1.6; }
  .promo-field button { font-size:13px; }
  .payment-state > div strong { font-size:14px; }
  .payment-state > div p { font-size:13px; }
  .flow-preview button:focus-visible { outline:2px solid #9bd9ff; outline-offset:3px; }
  .flow-preview button:active:not(:disabled) { transform:scale(.985); }
  @media(min-width:900px) {
    .screen.referral-screen { display:flex; flex-direction:column; justify-content:center; width:min(calc(100% - 64px),720px); min-height:100dvh; padding:40px 24px; }
    .referral-screen > * { width:100%; }
    .copy-toast,.copy-toast.without-dock { bottom:32px; }
    .screen.purchase-screen { width:min(calc(100% - 64px),760px); max-width:760px; min-height:100dvh; justify-content:center; padding:56px 24px; }
    .purchase-screen .purchase-total { width:100%; }
    .screen.chat-screen { padding-top:28px; padding-bottom:24px; }
    .purchase-screen .plan-viewport { margin:20px 0 0; overflow:visible; }
    .purchase-screen .plan-strip { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; overflow:visible; padding:0; scroll-padding:0; }
    .purchase-screen .plan-card { width:auto; min-width:0; padding:16px; }
    .purchase-screen .plan-arrow,.purchase-screen .plan-viewport::before,.purchase-screen .plan-viewport::after { display:none; }
  }
  @media(min-width:1400px) { main .purchase-screen,main .referral-screen,main .connect-page { zoom:1; min-height:100dvh; } }
  @media(max-width:380px) { .referral-screen img.referral-gift-art { width:248px; height:215px; } }
  @media(max-width:767px) { .flow-preview button.system-back.telegram-mobile-hidden { display:none; } }
  @media(prefers-reduced-motion:reduce) {
    .flow-preview *, .flow-preview *::before, .flow-preview *::after { animation-duration:0s !important; transition-duration:0s !important; scroll-behavior:auto !important; }
  }

  /* Fixed price slots preserve the original cabinet surfaces. */
  .plan-card { display:grid; grid-template-rows:22px 26px 36px 22px; align-content:start; align-items:center; gap:8px; min-height:174px; padding:18px; }
  .plan-card.active { transform:none; }
  .plan-card > span { font-size:14px; line-height:22px; }
  .plan-card > em { justify-self:start; align-self:center; margin:0; padding:3px 8px; font-size:11px; line-height:18px; font-style:normal; border-radius:9px; }
  .plan-badge.empty { visibility:hidden; }
  .plan-card > strong { display:flex; align-items:baseline; gap:4px; margin:0; font-size:25px; line-height:32px; letter-spacing:-.045em; white-space:nowrap; }
  .plan-card > strong b { font-size:12px; letter-spacing:0; }
  .plan-money { white-space:nowrap; }
  .plan-card > small { margin:0; color:#c2ccd9; font-size:12px; line-height:20px; }
  .plan-card > i { top:15px; right:14px; }
  .custom-builder { gap:14px; }
  .custom-control,.addon-block { padding:20px; border-radius:24px; }
  .custom-control header > span,.addon-block h2 { color:var(--text); font-size:16px; font-weight:650; }
  .custom-control header > strong { font-size:16px; }
  .custom-control > small,.addon-block > small { color:#bcc8d7; font-size:14px; line-height:1.6; }
  .custom-options { margin-top:18px; gap:8px; }
  .custom-options button { min-height:46px; border-radius:14px; color:#e0e8f1; font-size:14px; font-weight:650; }
  .custom-options button:hover:not(.active),.addon-grid button:hover:not(.active) { background:#1b2a3a; }
  .device-stepper { margin-top:18px; }
  .device-stepper button { border-radius:14px; }
  .flow-preview .custom-quote { display:grid; align-items:stretch; justify-content:stretch; gap:20px; padding:20px; border:1px solid rgba(166,211,244,.12); border-radius:24px; background:var(--surface); color:var(--text); }
  .custom-quote h2 { margin:0; color:var(--text); font-size:16px; line-height:24px; font-weight:650; }
  .custom-summary { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; margin:0; }
  .custom-summary > div { display:grid; align-content:start; gap:6px; min-width:0; }
  .custom-summary > div:nth-child(2) { text-align:center; }
  .custom-summary > div:last-child { text-align:right; }
  .custom-summary dt { color:#bcc8d7; font-size:13px; line-height:20px; }
  .custom-summary dd { margin:0; color:var(--text); font-size:16px; line-height:24px; font-weight:650; font-variant-numeric:tabular-nums; }
  .custom-total { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:flex-start; gap:10px 16px; padding-top:18px; border-top:1px solid rgba(166,211,244,.12); }
  .custom-price { display:flex; flex:1 1 150px; flex-direction:column; gap:6px; min-width:0; }
  .custom-amount { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 10px; }
  .custom-amount strong { color:var(--text); font-size:32px; line-height:38px; font-weight:750; letter-spacing:-.035em; white-space:nowrap; }
  .custom-amount del { color:#9aa9bb; font-size:14px; line-height:22px; font-weight:500; white-space:nowrap; }
  .custom-monthly { padding-top:9px; color:#bcc8d7; font-size:13px; line-height:20px; white-space:nowrap; }
  .addon-block h2 { margin-bottom:18px; }
  .addon-grid { gap:10px; }
  .addon-grid button { min-height:60px; padding:0 16px; border-radius:16px; }
  .addon-grid b { font-size:15px; font-weight:650; }
  .addon-grid span { font-size:16px; font-weight:700; white-space:nowrap; }
  .addons-screen .total-row { font-size:15px; }
  .addons-screen .total-row small { font-size:14px; color:#c2ccd9; }
  .screen.support-screen { margin-inline:auto; }
  @media(min-width:900px) {
    main .screen.support-screen { display:flex; flex-direction:column; justify-content:center; width:min(calc(100% - 64px),760px); min-height:100dvh; padding:32px 24px 112px; zoom:1; }
    .purchase-screen .plan-card { min-height:174px; padding:18px 14px; }
    .custom-builder { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .custom-builder .custom-control:nth-child(3),.custom-builder .custom-quote { grid-column:1 / -1; }
  }


  .chat-typing { display:flex; align-items:center; gap:10px; padding:12px 16px; color:#bcc8d7; font-size:13px; }
  .chat-typing > span { display:flex; gap:4px; }
  .chat-typing i { width:5px; height:5px; border-radius:50%; background:#9bd9ff; animation:typing-dot 1.2s ease-in-out infinite; }
  .chat-typing i:nth-child(2) { animation-delay:.15s; }
  .chat-typing i:nth-child(3) { animation-delay:.3s; }
  @keyframes typing-dot { 0%,60%,100% { transform:translateY(0); opacity:.5; } 30% { transform:translateY(-3px); opacity:1; } }


  .support-screen .support-hero > div > span { font-size:13px; color:#bcc8d7; }
  .support-screen .support-hero h2 { margin:14px 0 12px; font-size:32px; }
  .support-screen .support-hero p { max-width:330px; font-size:15px; line-height:1.65; color:#c2ccd9; }
  .support-screen .support-hero button { margin-top:18px; font-size:15px; min-height:48px; }
  .support-screen .section-label span { font-size:15px; }
  .support-screen .section-label small { font-size:13px; }
  .support-screen .faq-copy b { font-size:15px; }
  .support-screen .faq-copy small { font-size:14px; line-height:1.65; }
  .login-change-email{display:block;margin:12px auto 0;padding:10px 14px;border:0;background:transparent;color:#acd9f3;font-size:12px;font-weight:600;text-decoration:underline;text-underline-offset:4px}
  /* Equal title gutters keep Back/Close controls from shifting the title. */
  .payment-method-sheet header, .support-topic-panel header {
    position: relative;
    justify-content: center;
    min-height: 44px;
    padding-inline: 44px;
    text-align: center;
  }
  .payment-method-sheet header > button, .support-topic-panel header > button {
    position: absolute;
    right: 0;
    top: 0;
    margin: 0;
  }
  .payment-method-sheet h2 { font-size: clamp(20px, 5.5vw, 24px); }
  .autorenew > i { flex: 0 0 30px; min-width: 30px; aspect-ratio: 1; }
  .autorenew > span { flex: 1; min-width: 0; }
  .autorenew:focus-visible { outline: 2px solid #9bd9ff; outline-offset: 3px; }
  .payment-method-backdrop, .paid-trial-backdrop, .logout-backdrop, .qr-backdrop {
    padding-top: calc(var(--safe-top-flow) + 16px);
    padding-bottom: calc(var(--safe-bottom-flow) + 16px);
    padding-left: calc(var(--safe-left) + 16px);
    padding-right: calc(var(--safe-right) + 16px);
  }
  .paid-trial-card, .logout-dialog, .qr-dialog {
    max-height: calc(100dvh - var(--safe-top-flow) - var(--safe-bottom-flow) - 32px);
    overflow-y: auto;
  }
  .paid-trial-card > h2 { text-align: center; }
  @media (max-width: 899px) {
    .dock {
      left: calc((100% + var(--safe-left) - var(--safe-right)) / 2);
      width: min(calc(100% - var(--safe-left) - var(--safe-right)), 460px);
    }
  }
  @media (min-width: 900px) {
    .telegram-webapp .screen {
      padding-top: max(64px, calc(var(--safe-top-flow) + 12px));
      padding-bottom: max(52px, calc(var(--safe-bottom-flow) + 12px));
    }
  }
  /* iOS exposes SF Pro through the system font, including optical sizing.
     Keep the ArcVPN wordmark and day counter in the original brand face. */
  @supports (-webkit-touch-callout: none) {
    .flow-preview { font-family: -apple-system, BlinkMacSystemFont, 'Manrope', sans-serif; }
    .brand, .days { font-family: 'Manrope', 'Inter', sans-serif; }
  }
</style>
