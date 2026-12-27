<script>
  import { onMount, tick } from 'svelte'
  import { fly, slide } from 'svelte/transition'
  import { sineInOut } from 'svelte/easing'
  import { fetchPublicConfig } from '../lib/api.js'
  import ArcIcon from '../components/ArcIcon.svelte'
  import LandingScene from '../components/LandingScene.svelte'
  import { cabinetQr } from '../lib/cabinetQr.js'
  import { daysWord } from '../lib/format.js'

  import LandingTour from '../components/LandingTour.svelte'
  import gift from '../cabinet/assets/referral-gift-phone-v4.webp'

  const base = import.meta.env.BASE_URL
  const productNames = { economy: 'Эконом', standard: 'Стандарт', family: 'Семейный' }
  const navigation = [
    ['apps','Подключение'], ['subscription','Пробный доступ'],
    ['tariffs','Тарифы'], ['faq','Вопросы'],
  ]
  const topLinks = navigation.filter(([id]) => id !== 'subscription')
  const faqs = [
    ['Как подключить ArcVPN?', 'Выберите пробный доступ или оплатите тариф. В кабинете нажмите «Подключить VPN», укажите устройство и установите Happ или INCY. Импортируйте подписку и включите VPN в приложении. Искать отдельное приложение ArcVPN в магазине не нужно.'],
    ['Как подключить ещё одно устройство?', 'Откройте кабинет на новом устройстве и повторите подключение по той же ссылке. Лимит зависит от тарифа. В разделе «Устройства» можно отключить старое устройство или добавить место.'],
    ['Где найти официальный сайт и бота ArcVPN?', 'Адрес сайта — arccnet.space. Перейти в официальный Telegram-бот можно по ссылке «Telegram-бот» внизу этой страницы. Ссылки на приложения для вашей системы есть в личном кабинете.'],
    ['Что произойдёт после пробного дня?', 'Сам по себе бесплатный день на сайте не требует карты и не запускает списания. Можно выбрать тариф или, если предложение доступно, продлить пробный период на 7 дней за 10 ₽ с отдельным согласием на автопродление тарифа «Стандарт».'],
    ['Что делать, если VPN не подключается?', 'Обновите подписку в приложении, выберите «Автовыбор» и подключитесь заново. Если это не помогло, напишите в поддержку. Укажите модель устройства и приложите скриншот ошибки.'],
  ]
  const fallbackTariffs = import.meta.env.DEV ? [
    ['economy',1,95,2,0],['standard',1,145,3,45],['family',1,329,8,115],
    ['economy',3,259,2,0],['standard',3,399,3,45],['family',3,899,8,115],
    ['economy',6,479,2,0],['standard',6,759,3,45],['family',6,1699,8,115],
    ['economy',12,929,2,0],['standard',12,1469,3,45],['family',12,3389,8,115],
  ].map((p, i) => ({ id:i+1, product_code:p[0], period_months:p[1], price_rub:p[2], monthly_rub:Math.round(p[2]/p[1]), device_limit:p[3], lte_quota_gb:p[4] })) : []

  let skyHeight = 0
  let skyPosition = 0
  let moreOpen = false
  let moreHovered = false
  let moreTimer
  let qrTimer
  let moreButton
  let more

  // A brief pointer pass starts one complete fold, independent of hover lifetime.
  function foldLogo(link) {
    const mark = link.querySelector('img')
    const play = event => {
      if (reducedMotion || (event.type === 'focus' ? !link.matches(':focus-visible') : event.pointerType !== 'mouse')) return
      mark.classList.add('folding')
    }
    const finish = () => mark.classList.remove('folding')
    link.addEventListener('pointerenter', play)
    link.addEventListener('focus', play)
    mark.addEventListener('animationend', finish)
    mark.addEventListener('animationcancel', finish)
    return {
      destroy() {
        link.removeEventListener('pointerenter', play)
        link.removeEventListener('focus', play)
        mark.removeEventListener('animationend', finish)
        mark.removeEventListener('animationcancel', finish)
      }
    }
  }

  function enterMore(event) {
    clearTimeout(moreTimer)
    if (event.pointerType !== 'mouse' || !matchMedia('(hover:hover) and (min-width:961px)').matches) return
    qrOpen = false
    if (!moreOpen) {
      moreHovered = true
      moreOpen = true
    }
  }

  function leaveMore(event) {
    if (event.pointerType !== 'mouse') return
    // Allow a diagonal path from the button into the wider list.
    moreTimer = setTimeout(() => {
      if (!more.querySelector('.extra:focus-within')) moreOpen = false
    }, 140)
  }

  function toggleMore(event) {
    clearTimeout(moreTimer)
    qrOpen = false
    // The mouse enters before the first click. Keep that click from closing the list.
    moreOpen = !moreOpen || (moreHovered && event.detail > 0)
    moreHovered = false
  }

  let introHeight = 0
  let tint = 0
  let compact = false
  // Both popovers and the cabinet action follow the same scroll threshold.
  $: darkHeader = tint >= .50
  let hero
  let menuOpen = false
  let menuButton
  let header
  let loading = true
  let activeSection = 'top'
  let qr = ''
  let qrOpen = false
  let qrPending = false

  function moveLight(event) {
    if (reducedMotion || event.pointerType !== 'mouse') return
    const button = event.currentTarget
    const bounds = button.getBoundingClientRect()
    button.style.setProperty('--light-x', (event.clientX - bounds.left) + 'px')
    button.style.setProperty('--light-y', (event.clientY - bounds.top) + 'px')
  }

  function hideLoginCode() {
    clearTimeout(qrTimer)
    qrTimer = setTimeout(() => qrOpen = false, reducedMotion ? 0 : 110)
  }

  async function showLoginCode() {
    clearTimeout(qrTimer)
    if (!matchMedia('(hover:hover) and (min-width:961px)').matches) return
    moreOpen = false
    qrOpen = true
    if (qr || qrPending) return
    qrPending = true
    try {
      qr = await cabinetQr(new URL('/app', location.origin).href)
    } catch {
      qrOpen = false
    } finally {
      qrPending = false
    }
  }

  let builderOpen = false
  const currency = new Intl.NumberFormat('ru-RU')
  const price = n => currency.format(n) + '\u00a0₽'
  const term = n => n === 12 ? 'год' : n === 1 ? 'месяц' : n === 3 ? '3 месяца' : '6 месяцев'
  const deviceWord = n => n === 1 ? 'устройство' : n >= 2 && n <= 4 ? 'устройства' : 'устройств'

  async function toggleMenu() {
    menuOpen = !menuOpen
    if (menuOpen) {
      await tick()
      header.querySelector('.links a')?.focus({ preventScroll: true })
    }
  }

  function dismissMenu(event) {
    if (event.key === 'Escape' || !header.contains(event.target)) qrOpen = false
    if (moreOpen) {
      if (event.key === 'Escape') {
        moreOpen = false
        moreButton.focus()
      } else if (!more.contains(event.target)) moreOpen = false
    }
    if (!menuOpen) return
    if (event.key === 'Escape') {
      menuOpen = false
      menuButton.focus()
    } else if (!header.contains(event.target)) menuOpen = false
  }

  let tariffs = []
  let config = {}
  $: telegramTrialDays = Number(config.telegram_trial_days || 0)
  let dataError = false
  const periods = [1,3,6,12]
  let selectedPeriod = 3
  let openFaq = -1
  let customMonths = 3
  let customDevices = 3
  let customLte = 45
  let customQuote = null
  let quoteBusy = true
  let quoteTimer
  let quoteRequest
  let reducedMotion = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

  $: popover = { y:-7, duration:reducedMotion || compact ? 0 : 270, easing:sineInOut }
  $: best = tariffs.filter(plan => plan.monthly_rub > 0 && productNames[plan.product_code])
    .reduce((lowest, plan) => !lowest || plan.monthly_rub < lowest.monthly_rub ? plan : lowest, null)
  $: renewal = tariffs.find(plan => plan.product_code === 'standard' && plan.period_months === 1)
  $: periodTariffs = tariffs.filter(item => Number(item.period_months) === selectedPeriod && productNames[item.product_code])
  $: if (builderOpen) scheduleQuote(customMonths, customDevices, customLte)

  function track(event, details = {}) {
    window.dataLayer?.push({ event, ...details })
  }
  function cabinetUrl(params = {}) {
    const query = new URLSearchParams(params)
    return `/app${query.size ? `?${query}` : ''}`
  }
  function scheduleQuote(months, devicesCount, lte) {
    clearTimeout(quoteTimer)
    quoteRequest?.abort()
    quoteRequest = new AbortController()
    quoteBusy = true
    quoteTimer = setTimeout(() => loadQuote(months, devicesCount, lte, quoteRequest.signal), 180)
  }
  function previewCustomPrice(months, devicesCount, lte) {
    const prices = Object.fromEntries(fallbackTariffs.filter((plan) => plan.period_months === months).map((plan) => [plan.product_code, plan.price_rub]))
    if (!prices.economy || !prices.standard || !prices.family) return 0
    const standardDelta = prices.standard - prices.economy
    const deviceRate = standardDelta / 5
    const firstBypassRate = (standardDelta - deviceRate) / 45
    const upperBypassRate = (prices.family - prices.economy - 6 * deviceRate - 45 * firstBypassRate) / 70
    const basePrice = Math.max(1, Math.round(prices.economy + (devicesCount - 2) * deviceRate + Math.min(lte,45) * firstBypassRate + Math.max(0,lte - 45) * upperBypassRate))
    if (devicesCount === 2 && lte === 0) return prices.economy
    if (devicesCount === 3 && lte === 45) return prices.standard
    if (devicesCount === 8 && lte === 115) return prices.family
    let price = Math.ceil(basePrice * 1.08)
    if (lte > 0) price = Math.max(price, 100 * months)
    if (devicesCount <= 3 && lte <= 45) price = Math.min(price, prices.standard - 1)
    if (devicesCount <= 8 && lte <= 115) price = Math.min(price, prices.family - 1)
    return price
  }
  async function loadQuote(months, devicesCount, lte, signal) {
    if (import.meta.env.DEV) {
      const price = previewCustomPrice(months, devicesCount, lte)
      customQuote = price ? { price_rub:price, monthly_rub:Math.round(price/months), preview:true } : null
      quoteBusy = false
      return
    }
    try {
      const qs = new URLSearchParams({ period_months: months, device_limit: devicesCount, lte_quota_gb: lte })
      const response = await fetch(`/api/public/custom-tariff-quote?${qs}`, { signal })
      if (!response.ok) throw new Error('quote')
      const quote = await response.json()
      if (!signal.aborted) customQuote = quote
    } catch (_) {
      if (!signal.aborted) customQuote = null
    } finally {
      if (!signal.aborted) quoteBusy = false
    }
  }

  async function loadPublicData() {
    loading = true
    dataError = false
    if (import.meta.env.DEV) {
      tariffs = fallbackTariffs
      config = await fetchPublicConfig().catch(() => ({}))
      loading = false
      return
    }
    const read = async url => {
      const response = await fetch(url)
      if (!response.ok) throw new Error('Public data unavailable')
      return response.json()
    }
    await Promise.all([
      read('/api/public/tariffs').then(data => {
        if (!Array.isArray(data.tariffs) || !data.tariffs.length) throw new Error('Empty catalog')
        tariffs = data.tariffs
      }).catch(() => { dataError = true }).finally(() => { loading = false }),
      read('/api/public/config').then(data => { config = data }).catch(() => {}),
    ])
  }
  function selectTariff(plan) {
    track('landing_tariff_select', { product: plan.product_code, months: plan.period_months })
    location.href = cabinetUrl({ screen: 'tariffs', product: plan.product_code, months: plan.period_months })
  }
  function followGift(node) {
    const near = matchMedia('(hover:hover) and (pointer:fine) and (prefers-reduced-motion:no-preference)')
    const image = node.querySelector('img')
    const reset = () => image.style.removeProperty('transform')
    function move(event) {
      if (!near.matches || event.pointerType !== 'mouse') return
      const box = node.getBoundingClientRect()
      const x = (event.clientX - box.left) / box.width * 2 - 1
      const y = (event.clientY - box.top) / box.height * 2 - 1
      const strength = Math.min(1, Math.max(0, (1 - Math.hypot(x, y)) * 3))
      if (!strength) return reset()
      const dx = x * strength, dy = y * strength
      image.style.transform = `perspective(620px) translate(${dx*16}px,${dy*14}px) rotateX(${-dy*12}deg) rotateY(${dx*14}deg) rotateZ(${dx*4}deg)`
    }
    node.addEventListener('pointermove', move)
    node.addEventListener('pointerleave', reset)
    near.addEventListener('change', reset)
    return { destroy() {
      node.removeEventListener('pointermove', move)
      node.removeEventListener('pointerleave', reset)
      near.removeEventListener('change', reset)
    } }
  }

  function reveal(node) {
    if (!window.IntersectionObserver) return
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        observer.unobserve(entry.target)
        if (!reducedMotion && entry.boundingClientRect.top > 0) {
          entry.target.classList.add('arriving')
        }
      }
    })
    for (const part of node.querySelectorAll('#apps h2, .platforms, .gift, .access article, .pricing-head, .compare, .custom-plan, aside, .faq h2, .answers')) {
      observer.observe(part)
    }
    return { destroy: () => observer.disconnect() }
  }

  onMount(() => {
    document.title = 'ArcVPN — VPN для телефона и компьютера'
    const description = document.querySelector('meta[name="description"]')
    if (description) description.content = 'ArcVPN — VPN для iPhone, Android, Windows и Linux. Подключение через Happ и INCY, безлимитный основной трафик, тарифы и поддержка.'
    document.documentElement.classList.add('landing-document')
    const initialData = loadPublicData()
    let scrollFrame
    const sections = [...document.querySelectorAll('[data-nav-section]')].reverse()
    const updateScroll = () => {
      skyHeight = hero.offsetHeight
      skyPosition = Math.min(skyHeight, Math.max(0, scrollY))
      // Contrast follows the sky behind the centre of the text.
      tint = (skyPosition + header.offsetHeight / 2) / Math.max(1, skyHeight)
      compact = innerWidth <= 960
      if (!compact) menuOpen = false
      else {
        qrOpen = false
        moreOpen = false
      }
      const current = sections.find(section => section.getBoundingClientRect().top <= innerHeight * .35)
      activeSection = scrollY + innerHeight >= document.documentElement.scrollHeight - 2 ? 'faq' : current?.id || 'top'
      scrollFrame = null
    }
    const handleScroll = () => { if (!scrollFrame) scrollFrame = requestAnimationFrame(updateScroll) }
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const changeMotion = (event) => reducedMotion = event.matches
    const sizing = new ResizeObserver(handleScroll)
    sizing.observe(hero)
    motion.addEventListener('change', changeMotion)
    addEventListener('scroll', handleScroll, { passive: true })
    addEventListener('resize', handleScroll, { passive: true })
    updateScroll()
    const anchor = document.getElementById(location.hash.slice(1))
    if (anchor) {
      anchor.scrollIntoView({ behavior: 'instant' })
      const initialY = scrollY
      initialData.then(() => {
        if (anchor.isConnected && Math.abs(scrollY - initialY) < 2) {
          anchor.scrollIntoView({ behavior: 'instant' })
        }
      })
    }
    return () => {
      removeEventListener('scroll', handleScroll)
      removeEventListener('resize', handleScroll)
      cancelAnimationFrame(scrollFrame)
      sizing.disconnect()
      motion.removeEventListener('change', changeMotion)
      clearTimeout(quoteTimer)
      clearTimeout(moreTimer)
      clearTimeout(qrTimer)
      quoteRequest?.abort()
      document.documentElement.classList.remove('landing-document')
    }
  })
</script>

<svelte:head>
  <meta name="theme-color" content="#2e64ed" />
  <meta property="og:title" content="ArcVPN — VPN для телефона и компьютера" />
  <meta property="og:description" content="VPN для iPhone, Android, Windows и Linux. Подключение через Happ и INCY, тарифы и поддержка ArcVPN." />
</svelte:head>

<svelte:window on:keydown={dismissMenu} on:pointerdown={dismissMenu} on:focusin={dismissMenu}/>

<div class="landing">
  <a class="skip" href="#main">К содержанию</a>
  <header class:settled={tint>=.965} class:darkHeader
    class:expanded={menuOpen}
    style:--shade={Math.max(.04, Math.min(1, (tint - .235) * 5))}
    style:--sky-y={-skyPosition+'px'} style:--sky-height={skyHeight+'px'} bind:this={header}>
    <div class="sky" aria-hidden="true"></div>
    <div class="wrap bar">
      <a class="brand" use:foldLogo href="#top" aria-label="ArcVPN — наверх" on:click={() => menuOpen=false}>
        <img src={base+'assets/arc-flow/arc-logo.svg'} width="34" height="32" alt="" />ArcVPN
      </a>
      <nav class="links" aria-label="Основная навигация" id="sections">
        {#each topLinks as [id,title]}
          <a aria-current={activeSection===id?'location':undefined} href={'#'+id} on:click={() => menuOpen=false}>{title}</a>
        {/each}
        <div class="more" class:open={moreOpen} bind:this={more}
          on:pointerenter={enterMore} on:pointerleave={leaveMore}>
          <button bind:this={moreButton} aria-expanded={moreOpen} aria-controls="more-links"
            on:click={toggleMore}>Ещё <i><ArcIcon name="caret" size={16}/></i></button>
          {#if moreOpen || compact}
            <div class="extra" id="more-links" transition:fly|local={popover}>
              <a href="#subscription" aria-current={activeSection==='subscription'?'location':undefined}
                on:click={() => { menuOpen=false; moreOpen=false }}>Пробный доступ</a>
              {#each [[config.bot_url,'Telegram-бот'],[config.support_url,'Поддержка'],[config.status_url,'Статус сервиса']] as [url,label]}
                {#if url}
                  <a href={url} target="_blank" rel="noopener" on:click={() => { menuOpen=false; moreOpen=false }}>
                    {label} <ArcIcon name="external" size={15}/>
                  </a>
                {/if}
              {/each}
            </div>
          {/if}
        </div>
      </nav>
      <div class="account">
        <a class="login" href="/app" aria-label="Личный кабинет" on:mouseenter={showLoginCode} on:mouseleave={hideLoginCode}
          on:focus={showLoginCode} on:blur={() => qrOpen=false}
          on:click={() => track('landing_cabinet_click',{place:'nav'})}>
          Кабинет
          {#if qrOpen && qr}
            <span class="qr" aria-hidden="true" transition:fly|local={popover}>
              <span class="code" style:--mark={'url('+base+'assets/arc-flow/arc-logo.svg)'}>
                <img src={qr} alt="" width="186" height="186" />
              </span>
              <span class="qr-label">Открыть на телефоне</span>
            </span>
          {/if}
        </a>
      </div>
      <button class="menu" aria-label={menuOpen?'Закрыть меню':'Открыть меню'} aria-controls="sections"
        bind:this={menuButton} aria-expanded={menuOpen} on:click={toggleMenu}><span></span><span></span></button>
    </div>
  </header>

  <main id="main" use:reveal>
    <section class="hero" bind:this={hero} id="top" data-nav-section aria-labelledby="headline">
      <div class="sky" aria-hidden="true"></div>
      <div class="wrap intro" bind:clientHeight={introHeight}>
        <div class="actions">
          <a class="primary" href="/app" on:pointerenter={moveLight} on:pointermove={moveLight}
            on:click={() => track('landing_cabinet_click',{place:'hero'})}>
            <span>Без карты</span> Первый день бесплатно <ArcIcon name="arrow" size={16} />
          </a>
          <h1 id="headline">Один VPN для смартфона,<br /> планшета и&nbsp;компьютера</h1>
          <p>Все устройства в одной подписке.</p>
          <a class="terms quiet" href="#tariffs">
            {#if best}От {price(best.monthly_rub)} в месяц при оплате за {term(best.period_months)}
            {:else}Посмотреть тарифы{/if}
            <ArcIcon name="arrow" size={16}/>
          </a>
        </div>
      </div>
      <LandingScene scroll={skyPosition} start={introHeight} {skyHeight} {reducedMotion} />
    </section>

    <div class="wrap">
      <LandingTour />
      <section id="subscription" data-nav-section aria-labelledby="trial-title" class="trial block">
        <div class="gift">
          <h2 id="trial-title">Попробуйте<br /> бесплатно</h2>
          <div class="art" use:followGift>
            <img src={gift} width="450" height="517" loading="lazy" decoding="async" alt="" />
          </div>
        </div>
        <div class="access">
          <article>
            <div class="method"><ArcIcon name="telegram" size={23}/>Telegram</div>
            <h3>{telegramTrialDays>0 ? telegramTrialDays+' '+daysWord(telegramTrialDays) : 'Бот ArcVPN'}</h3>
            <p>{#if telegramTrialDays>0}Включено 5&nbsp;ГБ трафика обхода. {/if}Бот подскажет, какое приложение установить и как добавить подписку.</p>
            {#if config.bot_url}
              <a class="action" href={config.bot_url} target="_blank" rel="noopener" on:click={() => track('landing_trial_click',{channel:'bot'})}>
                Открыть бота <ArcIcon name="external" size={18}/>
              </a>
            {:else if !loading}
              <button class="inline" on:click={loadPublicData}>Обновить ссылку</button>
            {/if}
          </article>
          <article>
            <div class="method"><ArcIcon name="email" size={23}/>На сайте</div>
            <h3>1 день</h3>
            <p>Вход по почте без карты. Если есть предложение, ещё 7&nbsp;дней стоят 10&nbsp;₽. Нужно отдельно согласиться на автопродление «Стандарта»{renewal?' за '+price(renewal.price_rub)+' в месяц':''}.</p>
            <a class="action" href="/app" on:click={() => track('landing_trial_click',{channel:'site'})}>
              Войти по почте <ArcIcon name="arrow" size={18}/>
            </a>
          </article>
        </div>
      </section>
    </div>

    <section class="pricing block" id="tariffs" data-nav-section aria-labelledby="pricing-title">
      <div class="wrap">
        <div class="pricing-head">
          <div>
            <h2 id="pricing-title">Тарифы</h2>
            <p class="lead">Основной трафик безлимитный на всех тарифах.</p>
          </div>
          <div class="period-control" style:--period-index={periods.indexOf(selectedPeriod)} role="group" aria-label="Срок подписки">
            {#each periods as month}
              <button aria-pressed={selectedPeriod===month} on:click={() => selectedPeriod=month}>
                {month} {month===1?'месяц':'мес.'}
              </button>
            {/each}
          </div>
        </div>
        {#if periodTariffs.length}
          <div class="compare">
            {#each ['economy','standard','family'] as code}
              {@const plan = periodTariffs.find(item => item.product_code === code)}
              {#if plan}
                <article class:standard={code==='standard'}>
                  <h3>{productNames[code]}</h3>
                  <div class="limits">
                    <span>{plan.device_limit} {deviceWord(plan.device_limit)}</span>
                    <span>{plan.lte_quota_gb ? plan.lte_quota_gb+' ГБ обхода' : 'Без обхода'}</span>
                  </div>
                  <div class="cost">
                    {#key selectedPeriod}<strong>{price(plan.monthly_rub)}</strong>{/key} в месяц
                    {#if selectedPeriod>1}<small>{price(plan.price_rub)} за {term(selectedPeriod)}</small>{/if}
                  </div>
                  <button class="action" class:primary={code==='standard'} aria-label={'Выбрать '+productNames[code]} on:click={() => selectTariff(plan)}>
                    Выбрать <ArcIcon name="arrow" size={18}/>
                  </button>
                </article>
              {/if}
            {/each}
          </div>
        {:else}
          <div class="catalog" role="status">
            {#if loading}Загружаем тарифы…
            {:else}
              <p>{dataError ? 'Не удалось загрузить тарифы.' : 'На этот срок пока нет тарифов.'}</p>
              <button class="inline" on:click={loadPublicData}>Попробовать снова</button>
              <a class="inline" href="/app">Открыть кабинет</a>
            {/if}
          </div>
        {/if}
        <details class="custom-plan" bind:open={builderOpen}>
          <summary>
            <span class="plan-question">Нужны другие параметры?</span>
            <span class="plan-toggle"><ArcIcon name="options" size={20}/>Собрать свой тариф</span>
            <i><ArcIcon name="caret" size={20}/></i>
          </summary>
          <div class="custom-layout">
            <div class="custom-fields">
              <fieldset>
                <legend>Срок подписки</legend>
                <div class="custom-period" style:--period-index={periods.indexOf(customMonths)}>
                  {#each periods as month}
                    <button class:active={customMonths === month} aria-pressed={customMonths === month}
                      on:click={() => customMonths = month}>{month} мес.</button>
                  {/each}
                </div>
              </fieldset>
              <div class="device-range">
                <label for="device-limit">Устройства</label>
                <div class="device-count">
                  <button aria-label="На одно устройство меньше" disabled={customDevices <= 1}
                    on:click={() => customDevices--}><span aria-hidden="true">−</span></button>
                  <output for="device-limit">{customDevices}</output>
                  <button aria-label="На одно устройство больше" disabled={customDevices >= 15}
                    on:click={() => customDevices++}><span aria-hidden="true">+</span></button>
                </div>
                <input id="device-limit" aria-label="Количество устройств" type="range" min="1" max="15"
                  style:--progress={((customDevices - 1) / 14) * 100 + '%'} bind:value={customDevices}/>
              </div>
              <fieldset>
                <legend>Трафик обхода</legend>
                <div class="quota-options">
                  {#each [0,15,30,45,75,115,175,225,500] as gb}
                    <button class:active={customLte === gb} aria-pressed={customLte === gb}
                      on:click={() => customLte = gb}>{gb ? gb + ' ГБ' : 'Без обхода'}</button>
                  {/each}
                </div>
              </fieldset>
            </div>
            <div class="custom-result">
              <h3>Ваш тариф</h3>
              <dl>
                <div><dt>Срок подписки</dt><dd>{customMonths} мес.</dd></div>
                <div><dt>Устройства</dt><dd>{customDevices}</dd></div>
                <div><dt>Трафик обхода</dt><dd>{customLte ? customLte + ' ГБ' : 'Без обхода'}</dd></div>
              </dl>
              <div class="quote" aria-live="polite" aria-busy={quoteBusy}>
                {#if quoteBusy}
                  <span class="price-pending">Считаем стоимость…</span>
                {:else if customQuote}
                  <strong>{customQuote.price_rub.toLocaleString('ru-RU')} ₽</strong>
                  {#if customQuote.monthly_rub}<small>{customQuote.monthly_rub.toLocaleString('ru-RU')} ₽ в месяц</small>{/if}
                {:else}
                  <span>Цена недоступна</span>
                  <button on:click={() => scheduleQuote(customMonths, customDevices, customLte)}>Повторить расчёт</button>
                {/if}
              </div>
              <a class="action primary" href={cabinetUrl({ screen:'custom-tariff', months:customMonths, devices:customDevices, lte:customLte })}
                on:click={() => track('landing_custom_tariff_click')}>Создать тариф <ArcIcon name="arrow" size={20}/></a>
            </div>
          </div>
        </details>
        <aside>
          <h3>Что такое трафик обхода?</h3>
          <p>Специальные профили для сложных сетей расходуют отдельный запас гигабайтов. Когда он закончится, можно докупить трафик или перейти на обычные локации. У них и у «Автовыбора» лимита нет. Доступность зависит от сети, устройства и характера ограничений.</p>
          <a href="#tariffs" class="inline">Выбрать тариф с обходом <ArcIcon name="arrow" size={18}/></a>
        </aside>
      </div>
    </section>

    <section id="faq" data-nav-section class="wrap block faq" aria-labelledby="faq-title">
      <div>
        <h2 id="faq-title">Вопросы<br /> и&nbsp;ответы</h2>
      </div>
      <div class="answers">
        {#each faqs as [question,answer],i}
          <article>
            <h3>
              <button aria-expanded={openFaq===i} aria-controls={'answer-'+i} on:click={() => {
                openFaq = openFaq===i ? -1 : i
                if (openFaq===i) track('landing_faq_open',{index:i})
              }}>
                {question}
                <span><ArcIcon name="caret" size={21}/></span>
              </button>
            </h3>
            <div id={'answer-'+i}>
              {#if openFaq===i}<div transition:slide={{duration:reducedMotion?0:220}}><p>{answer}</p></div>{/if}
            </div>
          </article>
        {/each}
      </div>
    </section>
  </main>

  <footer class="wrap">
    <a class="brand" use:foldLogo href="#top" aria-label="ArcVPN — в начало">
      <img src={base+'assets/arc-flow/arc-logo.svg'} width="32" height="30" alt=""/>ArcVPN
    </a>
    <nav aria-label="Разделы сайта">
      <strong>Сервис</strong>
      {#each navigation as [id,title]}<a href={'#'+id}>{title}</a>{/each}
    </nav>
    <nav aria-label="Кабинет и помощь">
      <strong>Пользователям</strong>
      <a href="/app">Личный кабинет</a>
      {#if config.support_url}<a href={config.support_url}>Поддержка</a>{/if}
      {#if config.status_url}<a href={config.status_url}>Статус сервиса</a>{/if}
      <a href="/legal/user-agreement">Пользовательское соглашение</a>
    </nav>
    {#if config.bot_url || config.channel_url || config.instagram_url || config.tiktok_url}
      <nav aria-label="Сообщество">
        <strong>Сообщество</strong>
        {#if config.bot_url}<a href={config.bot_url} target="_blank" rel="noopener">Telegram-бот</a>{/if}
        {#each [['channel','Telegram-канал'],['instagram','Instagram'],['tiktok','TikTok']] as [channel,title]}
          {#if config[channel+'_url']}
            <a href={config[channel+'_url']} target="_blank" rel="noopener" on:click={() => track('landing_social_click',{channel})}>{title}</a>
          {/if}
        {/each}
      </nav>
    {/if}
    <small>© {new Date().getFullYear()} ArcVPN</small>
  </footer>
</div>

<style>
  @font-face {
    font-family: 'Inter Variable';
    src: url('@fontsource-variable/inter/files/inter-latin-wght-normal.woff2') format('woff2');
    font-weight: 400 800;
    font-display: swap;
  }
  @font-face {
    font-family: 'Inter Variable';
    src: url('@fontsource-variable/inter/files/inter-cyrillic-wght-normal.woff2') format('woff2');
    font-weight: 400 800;
    font-display: swap;
    unicode-range: U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116;
  }

  :global(html.landing-document) {
    background:#06070a;
    scroll-padding-top:88px;
    scroll-behavior:smooth;
  }
  :global(.landing-document body) { overscroll-behavior-y:auto; background:#06070a; }
  :global(.landing-document #app) { max-width:none; overflow:clip; }
  .landing {
    --sky-width:100%;
    --ink:#06070a;
    --paper:#f7f9ff;
    --card:#161619;
    --raised:#1b1e26;
    --control:#282d38;
    --muted:#a7afc1;
    --accent:#2e64ed;
    --link:#87aeff;
    --rule:rgb(191 205 247 / 9%);
    --edge:inset 0 0 0 1px var(--rule);
    --lens:linear-gradient(150deg,#414754,#2c303b);
    --soft-edge:inset 0 1px 0 rgb(255 255 255 / 10%),0 3px 9px rgb(0 0 0 / 16%);
    --spring:cubic-bezier(.2,.8,.26,1.28);
    --gutter:20px;
    --space:clamp(92px,9vw,128px);
    --measure:1030px;
    --section-gap:24px;
    font-family:'Inter Variable',-apple-system,BlinkMacSystemFont,Arial,sans-serif;
    font-weight:420;
    background:var(--ink);
    color:var(--paper);
    letter-spacing:-.018em;
    line-height:1.5;
    font-synthesis:none;
  }
  .wrap { width:min(var(--measure),100% - var(--gutter)*2); margin-inline:auto; }
  .block { margin-block:var(--space); }
  .landing :global(h2), h1, h3 { line-height:1.08; font-weight:610; letter-spacing:-.044em; text-wrap:balance; }
  .landing :global(h2) { font-size:36px; line-height:1.2; letter-spacing:-.032em; font-weight:550; }
  h3 { font-size:26px; line-height:1.16; letter-spacing:-.028em; font-weight:550; }
  p { color:var(--muted); text-wrap:pretty; }
  a,button,summary { font:inherit; letter-spacing:inherit; color:inherit; touch-action:manipulation; cursor:pointer; }
  .landing :global(:focus-visible) { outline:3px solid #b2d2ff; outline-offset:3px; }
  .skip { position:fixed; z-index:12; left:12px; top:10px; padding:12px; background:#15264d; transform:translateY(-160%); }
  .skip:focus { transform:none; }

  header {
    --tint-time:.23s cubic-bezier(.25,.55,.35,1);
    position:fixed; inset:0 0 auto; z-index:10; color:white; transition:color var(--tint-time);
  }
  /* The fixed strip shares the hero's texture coordinates and animation clock.
     Blend three baked phases of a radial wave, keeping scroll off the render loop. */
  .sky, .sky::before, .sky::after {
    position:absolute; inset:0; pointer-events:none; background-repeat:no-repeat;
    background-size:var(--sky-width) var(--sky-height,100%);
    background-position:center var(--sky-y,0px);
  }
  .sky { z-index:-1; background-color:var(--ink); background-image:url('../assets/landing/haze-sky-0.webp'); }
  .sky::before { content:''; background-image:url('../assets/landing/haze-sky-1.webp'); opacity:.2; }
  .sky::after { content:''; background-image:url('../assets/landing/haze-sky-2.webp'); opacity:.167; }
  @media (prefers-reduced-motion:no-preference) {
    .sky::before { animation:waveMiddle 12s linear infinite; }
    .sky::after { animation:waveFront 12s linear infinite; }
  }
  header.settled .sky { background:rgb(6 7 10 / 91%); backdrop-filter:blur(20px); }
  header.settled .sky::before, header.settled .sky::after { visibility:hidden; }
  header::after {
    content:''; pointer-events:none; position:absolute; inset:0 0 -95%; z-index:-1;
    background:linear-gradient(#0006 30%,transparent); opacity:var(--shade); transition:opacity var(--tint-time);
  }
  header.settled::after { opacity:0; }
  .bar {
    display:grid; height:70px; width:min(1160px,100% - 40px); grid-template-columns:1fr auto 1fr;
    align-items:center;
  }
  .brand { justify-self:start; display:inline-flex; align-items:center; gap:6px; font-size:23px; letter-spacing:-.055em; font-weight:710; }
  .brand img { object-fit:contain; width:29px; height:28px; transition:filter var(--tint-time); }
  .links { display:flex; gap:38px; align-items:center; }
  .links a,.more button {
    display:flex; align-items:center; min-height:44px; gap:5px; padding:0;
    color:inherit; font-size:17px; line-height:1.45; font-weight:500; letter-spacing:-.014em; transition:background-color .2s;
  }
  .settled .links > a[aria-current] { color:var(--link); }
  @media (min-width:961px) {
    .links > a,.more button {
      padding-inline:.8em; margin-inline:-.8em; border-radius:999px;
    }
    .links > a:focus-visible,.more button:focus-visible,.more.open button { background:#ffffff20; }
  }
  .more { position:relative; }
  .more i { display:flex; transform:rotate(90deg); transition:transform .28s var(--spring); }
  .more.open i { transform:rotate(-90deg); }
  .extra a { justify-content:space-between; }
  @media (min-width:961px) {
    .more:not(.open) .extra { pointer-events:none; }
    .extra {
      display:grid; position:absolute; top:calc(100% + 4px); left:-16px;
      padding:7px; border-radius:21px; width:216px;
    }
    .extra::before { content:''; position:absolute; inset:-5px 0 auto; height:6px; }
    .extra,.qr {
      background:white; color:#101526;
      transition:color var(--tint-time),background-color var(--tint-time);
    }
    .extra,.darkHeader .qr { box-shadow:var(--edge),0 14px 36px #00133e38; }
    .darkHeader .extra,.darkHeader .qr { background:var(--card); color:var(--paper); }
  }
  .extra a { padding-inline:14px; border-radius:15px; font-size:15px; }
  .account { position:relative; justify-self:end; }
  .menu { display:none; }
  .period-control::before,.custom-period::before {
    position:absolute; inset:5px auto 5px 0; border-radius:999px; pointer-events:none; background:var(--lens);
    box-shadow:var(--soft-edge); transition:transform .39s var(--spring);
  }
  .action,.login {
    display:inline-flex; justify-content:center; align-items:center; gap:10px;
    font-size:16px; font-weight:600; letter-spacing:-.012em; border-radius:999px;
    min-height:58px; padding:0 26px; background:var(--card); box-shadow:var(--edge);
    transition:filter .2s,transform .28s var(--spring),background-color .2s;
  }
  .login { min-height:38px; padding-inline:18px; font-size:16px; letter-spacing:-.02em; background:white; color:#101526; box-shadow:none;
    transition:color var(--tint-time),background-color var(--tint-time),transform .28s var(--spring); }
  .darkHeader .login { background:var(--accent); color:white; }
  .qr {
    position:absolute; right:0; top:calc(100% + 12px); width:250px; padding:6px 0 10px; z-index:2;
    display:grid; justify-items:center; gap:8px; font-size:16px; font-weight:550; letter-spacing:-.025em;
    border-radius:28px;
    box-shadow:0 0 0 1px #1015261a,0 10px 32px #07133a1a;
  }
  .qr::before { content:''; position:absolute; inset:-13px 0 auto; height:14px; }
  .qr-label { transition:transform var(--tint-time); }
  header:not(.darkHeader) .qr-label { transform:translateY(-12px); }
  /* Four modules of white space around the 186px, 29-module production QR. */
  .code { display:grid; place-items:center; padding:26px; border-radius:22px; background:white; }
  .code img,.code::after { display:block; grid-area:1/1; }
  .code::after {
    content:''; width:30px; height:27px; background:var(--accent);
    -webkit-mask:var(--mark) center/contain no-repeat;
    mask:var(--mark) center/contain no-repeat;
  }
  @keyframes menuIn { from { opacity:.5; transform:translateY(-5px); } }
  .action.primary { color:#fff; background:linear-gradient(165deg,#326cf3,#2357dc); box-shadow:inset 0 1px 0 #ffffff30,0 5px 18px #204ec923; }
  .inline { display:inline-flex; align-items:center; gap:8px; min-height:44px; color:var(--link); font-weight:530; transition:color .2s; }
  .action :global(.arc-icon),.inline :global(.arc-icon) { transition:transform .25s var(--spring); }

  .hero { position:relative; isolation:isolate; overflow:clip; text-align:center; }
  @keyframes waveMiddle {
    0%,100% { opacity:0.2; }
    6.25% { opacity:0.311; }
    12.5% { opacity:0.424; }
    18.75% { opacity:0.538; }
    25% { opacity:0.651; }
    31.25% { opacity:0.763; }
    37.5% { opacity:0.87; }
    43.75% { opacity:0.959; }
    50% { opacity:1.0; }
    56.25% { opacity:0.937; }
    62.5% { opacity:0.717; }
    68.75% { opacity:0.388; }
    75% { opacity:0.118; }
    81.25% { opacity:0.006; }
    87.5% { opacity:0.02; }
    93.75% { opacity:0.097; }
  }
  @keyframes waveFront {
    0%,100% { opacity:0.167; }
    6.25% { opacity:0.069; }
    12.5% { opacity:0.011; }
    18.75% { opacity:0.003; }
    25% { opacity:0.045; }
    31.25% { opacity:0.13; }
    37.5% { opacity:0.247; }
    43.75% { opacity:0.377; }
    50% { opacity:0.5; }
    56.25% { opacity:0.598; }
    62.5% { opacity:0.655; }
    68.75% { opacity:0.664; }
    75% { opacity:0.622; }
    81.25% { opacity:0.536; }
    87.5% { opacity:0.42; }
    93.75% { opacity:0.29; }
  }
  .intro { padding-top:112px; padding-bottom:56px; }
  h1 { font-size:48px; font-weight:520; letter-spacing:-.032em; line-height:1.1; color:white; }
  .actions .primary {
    position:relative; isolation:isolate;
    display:inline-flex; align-items:center; gap:7px; font-size:16px; line-height:24px; letter-spacing:-.02em;
    font-weight:600; color:white; margin-bottom:12px; border-radius:100px; padding:4px 11px 4px 4px;
    border:1px solid #ffffff24;
    transition:border-color .3s,transform .28s var(--spring);
  }
  @media (hover:hover) and (pointer:fine) and (prefers-reduced-motion:no-preference) {
    .actions .primary::before {
      content:''; position:absolute; inset:0; z-index:-1; pointer-events:none; border-radius:inherit;
      background:radial-gradient(ellipse 122px 36px at var(--light-x,50%) var(--light-y,50%), #ffffff30, #ffffff10 52%, transparent);
      opacity:0; transition:opacity .28s ease;
    }
    .actions .primary:hover::before { opacity:1; }
  }
  @media (prefers-reduced-motion:no-preference) {
    .brand img:global(.folding) { animation:fold-mark .58s cubic-bezier(.36,.03,.19,1); }
  }
  @keyframes fold-mark {
    0%,100% { transform:perspective(100px) rotateY(0) rotate(0) scale(1); }
    34% { transform:perspective(100px) rotateY(51deg) rotate(-8deg) scale(.9); }
    69% { transform:perspective(100px) rotateY(-12deg) rotate(3deg) scale(1.035); }
  }
  .actions .primary span {
    display:inline-flex; align-items:center; height:29px; padding-inline:9.5px;
    background:white; color:#071b49; font-size:14px; font-weight:640; letter-spacing:-.01em; border-radius:100px;
  }
  .actions p,.terms { color:white; font-size:17px; font-weight:490; letter-spacing:-.01em; line-height:1.45; }
  .actions p { margin:19px 0 0; }
  .terms { display:inline-flex; align-items:center; gap:7px; padding-bottom:6px; }
  .terms :global(.arc-icon) { transition:transform .28s var(--spring); }
  .actions .primary :global(.arc-icon svg) { stroke:currentColor; stroke-width:1.3; }
  .actions .primary:focus-visible { border-color:white; }
  @media (prefers-reduced-motion:no-preference) {
    .intro { animation:arrive .48s cubic-bezier(.16,.76,.26,1); }
    main :global(.arriving) { animation:enter-section .54s cubic-bezier(.2,.72,.24,1) backwards; }
    .access article+article { animation-delay:65ms; }
  }
  @keyframes enter-section {
    from { opacity:.22; transform:translateY(17px); }
  }
  @keyframes arrive { from { opacity:.35; transform:translateY(14px); } }

  .trial { display:grid; grid-template-columns:1fr 2.07fr; gap:var(--section-gap); }
  .gift { display:flex; flex-direction:column; justify-content:space-between; align-items:start; gap:14px; }
  .art { width:min(79%,240px); margin:0 0 -12px -18px; padding:12px; }
  .art img { width:100%; display:block; height:auto; transition:transform .42s cubic-bezier(.16,.76,.26,1); }
  .access { display:grid; grid-template-columns:1fr 1fr; gap:var(--section-gap); }
  .access article {
    display:flex; flex-direction:column; align-items:flex-start; min-width:0;
    background:var(--card); padding:clamp(22px,2vw,28px); border-radius:20px;
  }
  .method { display:flex; align-items:center; gap:10px; font-size:18px; font-weight:550; letter-spacing:-.025em; }
  .access h3 { margin-top:26px; font-size:36px; font-weight:550; }
  .access p { font-size:16px; margin:14px 0 28px; color:#b9bfcd; line-height:1.48; text-wrap:pretty; }
  .access .action { width:100%; margin-top:auto; min-height:50px; background:#28282e; box-shadow:none; }
  .pricing-head { display:flex; align-items:flex-end; justify-content:space-between; gap:18px; margin-bottom:26px; }
  .lead { font-size:17px; line-height:1.45; margin-top:12px; }
  .period-control,.custom-period {
    display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); padding:5px;
    position:relative; background:var(--card); border-radius:999px;
  }
  .period-control::before,.custom-period::before {
    content:''; left:5px; width:calc((100% - 10px)/4); transform:translateX(calc(var(--period-index)*100%));
  }
  .period-control button,.custom-period button {
    position:relative; border-radius:999px; font-size:15px; font-weight:520; min-height:44px;
    min-width:90px; padding-inline:10px; color:var(--muted); transition:color .18s;
  }
  .period-control button[aria-pressed=true],.custom-period button[aria-pressed=true] { color:white; }
  .compare { background:var(--card); border-radius:20px; padding-inline:32px; }
  .compare article {
    display:grid; grid-template-columns:1fr 1.15fr 1fr auto; align-items:center; gap:14px; min-height:108px;
    padding-block:20px;
  }
  .compare article+article { border-top:1px solid var(--rule); }
  .limits { display:grid; gap:4px; font-size:17px; }
  .limits span+span,.cost,.cost small { color:var(--muted); font-size:15px; }
  .cost { font-variant-numeric:tabular-nums; }
  .cost strong { display:inline-block; font-size:28px; font-weight:580; line-height:1.18; letter-spacing:-.04em; color:var(--paper); animation:amount .28s ease-out; }
  .cost small { display:block; margin-top:3px; }
  @keyframes amount { from { opacity:.45; transform:translateY(3px); } }
  .compare .action { min-height:46px; padding-inline:22px; }
  .compare article:not(.standard) .action { background:var(--control); }
  .catalog { display:flex; flex-wrap:wrap; align-items:center; gap:20px; min-height:12rem; }
  .custom-plan { background:var(--card); margin-top:12px; border-radius:20px; }
  summary { display:flex; align-items:center; gap:16px; padding:20px 32px; list-style:none; border-radius:20px; transition:background-color .18s; }
  summary::-webkit-details-marker { display:none; }
  .plan-question { color:var(--muted); }
  .plan-toggle { margin-left:auto; display:flex; align-items:center; gap:10px; font-weight:570; }
  summary i,.answers span { display:flex; transform:rotate(90deg); transition:transform .32s var(--spring); }
  details[open] i,.answers [aria-expanded=true] span { transform:rotate(-90deg); }
  .custom-layout { border-top:1px solid var(--rule); display:grid; grid-template-columns:minmax(0,1.5fr) minmax(270px,1fr); gap:8%; padding:38px 42px; }
  fieldset { border:0; min-width:0; }
  legend,label { font-size:17px; font-weight:540; }
  .custom-period,.quota-options { margin-top:14px; }
  .custom-period { background:var(--ink); }
  .custom-period button { min-width:0; }
  .device-range { display:grid; grid-template-columns:1fr auto; align-items:center; row-gap:14px; margin:30px 0; }
  .device-count { display:flex; align-items:center; text-align:center; }
  .device-count button { width:44px; height:44px; background:var(--control); border-radius:50%; font-size:22px; }
  .device-count button:disabled { opacity:.4; cursor:default; }
  .device-count output { min-width:50px; font-size:18px; }
  input[type=range] {
    grid-column:1/-1; width:100%; height:32px; appearance:none; cursor:pointer;
    background:linear-gradient(to right,var(--accent) var(--progress),#3b465b var(--progress)) center / 100% 6px no-repeat;
  }
  input::-webkit-slider-thumb { appearance:none; border-radius:50%; width:24px; height:24px; background:white; }
  input::-moz-range-thumb { border:0; border-radius:50%; width:24px; height:24px; background:white; }
  .quota-options { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; }
  .quota-options button { min-height:44px; padding:0 4px; color:#c9d1df; background:var(--control); border-radius:28px; font-size:15px; }
  .quota-options button.active { background:#162444; box-shadow:inset 0 0 0 1px #467df1; color:var(--paper); }
  .custom-result { align-self:center; }
  dl { margin:26px 0; display:grid; gap:10px; }
  dl div { display:flex; justify-content:space-between; gap:8px; }
  dt { color:var(--muted); }
  .quote { border-top:1px solid var(--rule); display:flex; flex-wrap:wrap; align-items:baseline; gap:12px; padding-top:18px; min-height:75px; margin-bottom:18px; }
  .quote strong { font-size:34px; font-weight:560; letter-spacing:-.04em; }
  .quote small { font-size:15px; color:var(--muted); }
  .quote button { color:var(--link); min-height:44px; }
  .custom-result a { width:100%; }
  aside { margin-top:34px; display:grid; grid-template-columns:1fr 2.07fr; gap:4px var(--section-gap); align-items:start; }
  aside h3 { font-size:20px; letter-spacing:-.02em; line-height:1.4; }
  aside p { grid-area:1/2/3/3; line-height:1.6; }
  aside .inline { justify-self:start; }
  .faq { display:grid; grid-template-columns:1fr 2.07fr; gap:var(--section-gap); }
  .answers { grid-area:1/2; border-radius:20px; align-self:start; background:var(--card); padding-inline:24px; }
  .answers article+article { border-top:1px solid var(--rule); }
  .answers button {
    display:flex; align-items:center; justify-content:space-between; width:100%; padding:18px 0;
    gap:16px; text-align:left; font-size:17px; font-weight:500; letter-spacing:-.01em; line-height:1.45;
  }
  .answers span { color:var(--muted); }
  .answers p { padding:0 4% 24px 0; font-size:17px; line-height:1.55; }
  footer {
    display:grid; grid-template-columns:1fr 1fr 1.4fr 1fr auto;
    align-items:start; gap:24px;
    border-top:1px solid #ffffff1c; padding:clamp(38px,4vw,62px) 0 clamp(58px,6vw,96px);
  }
  footer nav { display:flex; flex-direction:column; align-items:start; }
  footer strong,footer small { line-height:30px; }
  footer strong { font-weight:580; letter-spacing:-.024em; margin-bottom:5px; }
  footer small { grid-column:-2; font-size:15px; color:var(--muted); white-space:nowrap; }
  footer nav a {
    display:inline-flex; min-height:36px; align-items:center;
    color:#b6bdcc; line-height:1.35; transition:color .22s,transform .28s ease-out;
  }

  @media (hover:hover) {
    footer nav a:hover { transform:translateX(3px); }
    .links > a:hover,.more button:hover { background:#ffffff20; }
    .extra a:hover { background:#ffffff10; }
    header:not(.darkHeader) .more.open a:hover { background:#eef4ff; }
    .actions .primary:hover { border-color:white; }
    .terms:hover :global(.arc-icon) { transform:translateX(3px); }
    footer nav a:hover,.inline:hover,
    .period-control button:hover,.custom-period button:hover,.answers button:hover span { color:white; }
    /* Brighten only the button, keeping the nested QR panel at its actual colours. */
    .darkHeader .login:hover { background:#3574ff; }
    .action:hover,.device-count button:enabled:hover,.quota-options button:not(.active):hover { filter:brightness(1.16); }
    .action.primary:hover { filter:brightness(1.07); }
    .action:hover :global(.arc-icon),.inline:hover :global(.arc-icon) { transform:translateX(2px); }
    .custom-plan:not([open]) summary:hover { background:var(--raised); }
  }
  .actions .primary:active,.action:active,.login:active,.device-count button:enabled:active,.quota-options button:active { transform:scale(.97); }

  @media (max-width:1150px) {
    .landing { --section-gap:18px; }
    .links { gap:28px; }
    .trial,.faq,aside { gap:16px 4%; }
    .custom-layout { gap:6%; padding:28px; }
  }
  @media (max-width:960px) {
    .landing { --sky-width:145%; }
    .bar { display:flex; height:56px; width:calc(100% - var(--gutter)*2); }
    .account { margin-left:auto; }
    .qr { display:none; }
    .menu { display:grid; width:44px; height:44px; margin:0 -8px 0 7px; align-content:center; justify-content:center; gap:6px; }
    .menu span { background:currentColor; height:2px; width:21px; transition:transform .26s var(--spring); border-radius:4px; }
    .expanded .menu span:first-child { transform:translateY(4px) rotate(45deg); }
    .expanded .menu span+span { transform:translateY(-4px) rotate(-45deg); }
    .links,.more button { display:none; }
    .expanded .links {
      display:grid; position:absolute; inset:100% max(12px,3vw) auto; padding:8px;
      gap:0; max-height:calc(100dvh - 82px); overflow-y:auto; border-radius:21px;
      color:var(--paper); background:var(--card); box-shadow:0 14px 36px #00133e38; animation:menuIn .2s ease-out;
    }
    .extra { display:grid; }
    .links a { height:49px; padding-inline:14px; font-size:17px; border-radius:14px; }
    header:not(.darkHeader) .links { background:white; color:#101526; }
    header:not(.darkHeader) .links a:is(:active,:hover,[aria-current]) { background:#eef4ff; color:#1948c6; }
    .links [aria-current] { color:var(--link); }
    .intro { padding-top:88px; padding-bottom:40px; }
    .landing :global(h2) { font-size:28px; }
    h1 { font-size:clamp(26px,8.5vw,36px); }
    h1 br { display:none; }
    .actions .primary { margin-bottom:16px; padding:5px 10px 5px 5px; }
    .actions .primary span { padding-inline:9px; }
    .actions p,.terms { font-size:16px; }
    .login { min-height:32px; padding-inline:15px; font-size:14px; }
    .bar .brand { font-size:19px; }
    .bar .brand img { width:24px; height:23px; }
    .action { font-size:15px; padding-inline:20px; min-height:52px; gap:7px; }
    .trial { grid-template-columns:1fr; gap:24px; }
    .gift { flex-direction:row; align-items:center; justify-content:space-between; }
    .art { width:146px; margin:-8px 0; }
    .access h3 { margin-top:18px; }
    .lead { max-width:18em; font-size:16px; }
    .compare article { grid-template-columns:1fr 1fr 1fr auto; gap:8px; min-height:110px; }
    .compare .action { padding-inline:16px; min-height:46px; }
    .limits { font-size:16px; }
    .limits span+span,.cost,.cost small { font-size:14px; }
    .custom-period button { padding:0 2px; font-size:14px; }
    .quota-options button { font-size:14px; }
    .faq,aside { grid-template-columns:1fr; gap:16px; }
    aside p,.answers { grid-area:auto; }
    .faq h2 { text-wrap:wrap; }
    .faq h2 br { display:none; }
    .faq { gap:24px; }
    footer { grid-template-columns:1fr 1.55fr 1fr; gap:28px 20px; font-size:15px; }
    footer .brand { grid-area:1/1; }
    footer small { grid-area:1/3; justify-self:end; }
    footer nav:first-of-type { grid-column:1; }
  }
  @media (max-width:720px) {
    .landing {
      --gutter:clamp(16px,5vw,30px); --space:76px; --sky-width:225%;
    }
    .menu { margin-left:3px; }
    .actions .primary { font-size:clamp(13px,3.85vw,16px); gap:6px; }
    .actions .primary span { font-size:clamp(12px,3.5vw,14px); }
    .art { width:34%; max-width:142px; margin:-12px; }
    .access { grid-template-columns:1fr; gap:12px; }
    .access article { display:grid; grid-template-columns:1fr auto; gap:14px; align-items:center; padding:22px; border-radius:24px; }
    .method { font-size:17px; gap:8px; }
    .access h3 { font-size:24px; margin:0; }
    .access p { margin:0 0 6px; font-size:15px; }
    .access p,.access .action { grid-column:1/-1; }
    .access .action { min-height:50px; }
    .pricing-head { display:block; margin-bottom:16px; }
    .lead { margin:12px 0 24px; max-width:25em; }
    .period-control button,.custom-period button { min-width:0; padding:0 2px; font-size:14px; }
    .compare { padding-inline:18px; border-radius:22px; }
    .compare article { grid-template-columns:1fr auto; gap:12px 8px; padding-block:20px; }
    .compare h3 { font-size:21px; }
    .limits { font-size:15px; gap:1px; }
    .cost { grid-area:1/2/2/3; text-align:right; }
    .cost strong { font-size:21px; }
    .compare .action { min-height:44px; font-size:14px; gap:6px; justify-self:end; }
    .plan-question { display:none; }
    .plan-toggle { margin-left:0; }
    summary { padding:20px 18px; justify-content:space-between; font-size:15px; }
    .custom-layout { grid-template-columns:minmax(0,1fr); gap:32px; padding:22px 18px; }
    .quota-options { gap:6px; }
    aside { font-size:15px; gap:10px; margin-top:26px; }
    aside h3 { font-size:18px; }
    .answers { padding-inline:18px; border-radius:22px; }
    .answers button { padding-block:19px; font-size:16px; gap:12px; }
    .answers p { padding:0 0 20px; font-size:15px; }
    footer { grid-template-columns:1fr 1.15fr; padding:30px 0 42px; gap:28px 16px; }
    footer .brand { font-size:21px; }
    footer small { grid-area:1/2; justify-self:end; }
    footer nav a { min-height:41px; }
    footer nav:nth-of-type(3) { grid-column:1/-1; }
  }
  @media (max-width:374px) {
    .login { padding-inline:12px; }
    .actions .primary { padding-right:7px; gap:4px; }
    .actions .primary span { padding-inline:7px; }
    .terms { font-size:14px; }
    .period-control button,.custom-period button,.quota-options button { font-size:12px; }
    .cost,.cost small { font-size:12px; }
    .compare { padding-inline:13px; }
    .compare h3,.cost strong { font-size:18px; }
    .limits,.limits span+span { font-size:13px; }
    .compare .action { padding-inline:12px; }
    .custom-layout { padding:20px 12px; }
    footer { font-size:14px; gap:24px 12px; }
    .access article { padding:18px; }
    .access h3 { font-size:22px; }
    .method { font-size:16px; }
  }
  @media (prefers-reduced-motion:reduce) {
    :global(html.landing-document) { scroll-behavior:auto; }
    header::after,.landing :global(*),.period-control::before,.custom-period::before { transition:none !important; animation:none !important; }
  }
</style>
