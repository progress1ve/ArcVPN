<script>
  import { onMount, tick } from 'svelte'
  import { slide } from 'svelte/transition'
  import { fetchPublicConfig } from '../lib/api.js'
  import ArcIcon from '../components/ArcIcon.svelte'
  import LandingPlatformIcons from '../components/LandingPlatformIcons.svelte'
  import { daysWord } from '../lib/format.js'

  import LandingTour from '../components/LandingTour.svelte'
  import phones from '../assets/landing/cabinet-phones.webp'
  import gift from '../cabinet/assets/referral-gift-phone-v4.webp'
  import agent from '../cabinet/assets/support-agent-v2.webp'

  const base = import.meta.env.BASE_URL
  const productNames = { economy: 'Эконом', standard: 'Стандарт', family: 'Семейный' }
  const devices = [
    { id: 'iphone', label: 'iPhone / iPad', icon: 'apple' },
    { id: 'android', label: 'Android', icon: 'android' },
    { id: 'windows', label: 'Windows', icon: 'windows' },
    { id: 'linux', label: 'Linux', icon: 'linux' },
  ]

  const navigation = [
    ['top','Обзор'], ['apps','Как работает'], ['subscription','Пробный доступ'],
    ['tariffs','Тарифы'], ['faq','Вопросы'],
  ]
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

  let scrolled = false
  let menuOpen = false
  let menuButton
  let header
  let loading = true
  let activeSection = 'top'
  let sectionsNav
  let lensWidth = 0
  let lensOffset = 0

  function measureSelection() {
    const link = sectionsNav.querySelector('[aria-current]')
    if (link?.offsetWidth) {
      lensWidth = link.offsetWidth
      lensOffset = link.offsetLeft
    }
  }

  $: if (activeSection && sectionsNav) tick().then(measureSelection)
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
  onMount(() => {
    document.title = 'ArcVPN — VPN для телефона и компьютера'
    const description = document.querySelector('meta[name="description"]')
    if (description) description.content = 'ArcVPN — VPN для iPhone, Android, Windows и Linux. Подключение через Happ и INCY, безлимитный основной трафик, тарифы и поддержка.'
    document.documentElement.classList.add('landing-document')
    const initialData = loadPublicData()
    let scrollFrame
    const sections = [...document.querySelectorAll('[data-nav-section]')].reverse()
    const observer = new ResizeObserver(measureSelection)
    observer.observe(sectionsNav)
    const updateScroll = () => {
      scrolled = scrollY > 36
      const current = sections.find(section => section.getBoundingClientRect().top <= innerHeight * .35)
      activeSection = scrollY + innerHeight >= document.documentElement.scrollHeight - 2 ? 'faq' : current?.id || 'top'
      scrollFrame = null
    }
    const handleScroll = () => { if (!scrollFrame) scrollFrame = requestAnimationFrame(updateScroll) }
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const changeMotion = (event) => reducedMotion = event.matches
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
      observer.disconnect()
      cancelAnimationFrame(scrollFrame)
      motion.removeEventListener('change', changeMotion)
      clearTimeout(quoteTimer)
      quoteRequest?.abort()
      document.documentElement.classList.remove('landing-document')
    }
  })
</script>

<svelte:head>
  <meta name="theme-color" content="#06070a" />
  <meta property="og:title" content="ArcVPN — VPN для телефона и компьютера" />
  <meta property="og:description" content="VPN для iPhone, Android, Windows и Linux. Подключение через Happ и INCY, тарифы и поддержка ArcVPN." />
</svelte:head>

<svelte:window on:keydown={dismissMenu} on:pointerdown={dismissMenu} on:focusin={dismissMenu}/>

<div class="landing">
  <a class="skip" href="#main">К содержанию</a>
  <header class:scrolled class:expanded={menuOpen} bind:this={header}>
    <div class="wrap bar">
      <a class="brand" href="#top" aria-label="ArcVPN — наверх" on:click={() => menuOpen=false}>
        <img src={base+'assets/arc-flow/arc-logo.svg'} width="34" height="32" alt="" />ArcVPN
      </a>
      <nav class="links" aria-label="Основная навигация" id="sections" bind:this={sectionsNav}>
        <span class="lens" aria-hidden="true" style:width={lensWidth+'px'} style:transform={'translateX('+lensOffset+'px)'}></span>
        {#each navigation as [id,title]}
          <a aria-current={activeSection===id?'location':undefined} href={'#'+id} on:click={() => menuOpen=false}>{title}</a>
        {/each}
      </nav>
      <a class="login" href="/app" on:click={() => track('landing_cabinet_click',{place:'nav'})}>
        <ArcIcon name="identity" size={20} /> Личный кабинет
      </a>
      <button class="menu" aria-label={menuOpen?'Закрыть меню':'Открыть меню'} aria-controls="sections"
        bind:this={menuButton} aria-expanded={menuOpen} on:click={toggleMenu}><span></span><span></span></button>
    </div>
  </header>

  <main id="main">
    <section class="hero" id="top" data-nav-section aria-labelledby="headline">
      <div class="wrap intro">
        <div class="opening">
          <h1 id="headline">Один VPN для<br />всех устройств</h1>
          <p>Телефон и&nbsp;компьютер по&nbsp;одной ссылке.<br /> Первый день бесплатно, без&nbsp;карты.</p>
          <div class="actions">
            <a class="action primary" href="/app" on:click={() => track('landing_cabinet_click',{place:'hero'})}>
              Начать бесплатно <ArcIcon name="arrow" size={21} />
            </a>
            <a class="action quiet" href="#tariffs">Тарифы</a>
          </div>
          <div class="terms">
            {#if best}От {price(best.monthly_rub)} в месяц при оплате за {term(best.period_months)}
            {:else}Управление на сайте и в Telegram{/if}
          </div>
        </div>
        <picture aria-hidden="true">
          <img src={phones} width="1180" height="1316" fetchpriority="high" alt="" />
        </picture>
        <div class="platforms" aria-label="Поддерживаемые платформы">
          <LandingPlatformIcons />
          {#each devices as device}
            <span>
              <svg width="26" height="26" fill="currentColor" aria-hidden="true">
                <use href={'#landing-'+device.icon} />
              </svg>
              {device.label}
            </span>
          {/each}
        </div>
      </div>
    </section>

    <div class="wrap">
      <LandingTour />
      <section id="subscription" data-nav-section aria-labelledby="trial-title" class="trial block">
        <div class="gift">
          <h2 id="trial-title">Попробуйте<br /> бесплатно</h2>
          <img src={gift} width="450" height="517" loading="lazy" decoding="async" alt="" />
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
      {#if config.support_url}
        <a class="support" href={config.support_url}>
          <img src={agent} width="300" height="360" alt="" decoding="async" loading="lazy" />
          <span>Написать в поддержку</span><ArcIcon name="external" size={19}/>
        </a>
      {/if}
    </section>
  </main>

  <footer class="wrap">
    <div class="directory">
      <div class="signoff">
        <a class="brand" href="#top" aria-label="ArcVPN — в начало">
          <img src={base+'assets/arc-flow/arc-logo.svg'} width="32" height="30" alt=""/>ArcVPN
        </a>
        <a class="action primary" href="/app" on:click={() => track('landing_cabinet_click',{place:'footer'})}>
          Начать бесплатно <ArcIcon name="arrow" size={18} />
        </a>
      </div>
      <nav aria-label="Разделы сайта">
        {#each navigation as [id,title]}<a href={'#'+id}>{title}</a>{/each}
      </nav>
      <nav aria-label="Кабинет, помощь и сообщество">
        <a href="/app">Личный кабинет</a>
        {#if config.bot_url}<a href={config.bot_url} target="_blank" rel="noopener">Telegram-бот</a>{/if}
        {#if config.support_url}<a href={config.support_url}>Поддержка</a>{/if}
        {#if config.status_url}<a href={config.status_url}>Статус сервиса</a>{/if}
        {#each [['channel','Telegram-канал'],['instagram','Instagram'],['tiktok','TikTok']] as [channel,title]}
          {#if config[channel+'_url']}
            <a href={config[channel+'_url']} target="_blank" rel="noopener" on:click={() => track('landing_social_click',{channel})}>{title}</a>
          {/if}
        {/each}
      </nav>
    </div>
    <div class="meta">
      <small>© {new Date().getFullYear()} ArcVPN · Арк ВПН</small>
      <a href="/legal/user-agreement">Пользовательское соглашение</a>
    </div>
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
    scroll-padding-top:106px;
    scroll-behavior:smooth;
  }
  :global(.landing-document body) { overscroll-behavior-y:auto; background:#06070a; }
  :global(.landing-document #app) { max-width:none; overflow:clip; }
  .landing {
    --ink:#06070a;
    --paper:#f7f9ff;
    --card:#14161c;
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
    --gutter:clamp(20px,6.6vw,124px);
    --space:clamp(90px,9vw,146px);
    --measure:1220px;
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
  .landing :global(h2) { font-size:clamp(36px,3.8vw,56px); }
  h3 { font-size:clamp(24px,2vw,30px); letter-spacing:-.034em; }
  p { color:var(--muted); text-wrap:pretty; }
  a,button,summary { font:inherit; letter-spacing:inherit; color:inherit; touch-action:manipulation; cursor:pointer; }
  .landing :global(:focus-visible) { outline:3px solid #b2d2ff; outline-offset:3px; }
  .skip { position:fixed; z-index:12; left:12px; top:10px; padding:12px; background:#15264d; transform:translateY(-160%); }
  .skip:focus { transform:none; }

  header { position:fixed; inset:0 0 auto; z-index:10; transition:background .22s; }
  header.scrolled,header.expanded { background:rgb(6 7 10 / 87%); backdrop-filter:blur(20px); }
  .bar { height:96px; display:grid; grid-template-columns:1fr auto 1fr; align-items:center; transition:height .25s; }
  .scrolled .bar { height:76px; }
  .brand { justify-self:start; display:inline-flex; align-items:center; gap:9px; font-size:25px; letter-spacing:-.05em; font-weight:690; }
  .brand img { object-fit:contain; }
  .links {
    display:flex; position:relative; padding:5px; background:rgb(24 27 35 / 90%); border-radius:999px;
    box-shadow:var(--edge),var(--soft-edge); backdrop-filter:blur(26px) saturate(1.6);
  }
  .lens,.period-control::before,.custom-period::before {
    position:absolute; inset:5px auto 5px 0; border-radius:999px; pointer-events:none; background:var(--lens);
    box-shadow:var(--soft-edge); transition:transform .39s var(--spring),width .33s ease;
  }
  .links a,.login { display:flex; align-items:center; font-weight:520; font-size:15px; letter-spacing:-.018em; border-radius:999px; }
  .links a { height:42px; padding:0 clamp(12px,1.25vw,19px); color:#b6bfd1; position:relative; transition:color .18s; }
  .links [aria-current] { color:white; }
  .menu { display:none; }
  .action,.login {
    display:inline-flex; justify-content:center; align-items:center; gap:10px;
    font-size:16px; font-weight:600; letter-spacing:-.012em; border-radius:999px;
    min-height:58px; padding:0 26px; background:var(--card); box-shadow:var(--edge);
    transition:filter .2s,transform .28s var(--spring),background-color .2s;
  }
  .login { justify-self:end; min-height:46px; gap:8px; padding-inline:19px; font-size:15px; background:var(--raised); }
  .action.primary { color:#fff; background:linear-gradient(165deg,#326cf3,#2357dc); box-shadow:inset 0 1px 0 #ffffff30,0 5px 18px #204ec923; }
  .inline,.support { display:inline-flex; align-items:center; gap:8px; min-height:44px; color:var(--link); font-weight:530; transition:color .2s; }
  .action :global(.arc-icon),.inline :global(.arc-icon) { transition:transform .25s var(--spring); }

  .hero { position:relative; isolation:isolate; }
  .hero::before,footer::before {
    content:''; pointer-events:none; position:absolute; z-index:-1;
    background:url('../cabinet/assets/home-light.webp') center top/100% 100% no-repeat;
    mask-image:radial-gradient(ellipse 52% 96% at top,#000 38%,transparent 99%);
  }
  .hero::before {
    --center:calc(50% + min(22vw,305px));
    --width:min(94vw,1430px);
    inset:0 0 auto; height:min(50vw,760px); opacity:.82;
    background-size:var(--width) 100%;
    background-position:calc(50% + min(22vw,305px)) top;
    mask-image:radial-gradient(ellipse calc(var(--width) / 2) 96% at var(--center) top,#000 38%,transparent 99%);
  }
  .intro {
    padding-top:clamp(116px,9.3vw,148px);
    display:grid; grid-template-columns:1fr 45%; grid-template-rows:1fr auto;
    align-items:center;
  }
  .opening { padding-block:4% 1%; }
  h1 { font-size:clamp(48px,5.55vw,82px); line-height:1.055; letter-spacing:-.052em; margin-left:-.043em; }
  .opening p { font-size:clamp(18px,1.52vw,22px); max-width:23em; margin:26px 0 34px; color:#bdc5d6; line-height:1.46; }
  .actions { display:flex; gap:12px; }
  .quiet { padding-inline:34px; }
  .terms { color:var(--muted); font-size:15px; margin-block:17px 0; }
  .intro picture { display:block; grid-area:1/2/3/3; pointer-events:none; animation:arrive .65s cubic-bezier(.2,.8,.22,1); }
  .intro img { width:100%; height:auto; display:block; }
  .platforms { display:flex; gap:clamp(20px,2vw,32px); padding-bottom:6%; }
  .platforms span { display:inline-flex; align-items:center; gap:9px; font-weight:480; color:#c6cddd; }
  .platforms svg { flex:none; display:block; color:var(--paper); }
  @keyframes arrive { from { opacity:.35; transform:translateY(14px); } }

  .trial { display:grid; grid-template-columns:32% 1fr; gap:6%; }
  .gift { display:flex; flex-direction:column; align-items:flex-start; gap:18px; }
  .gift img { width:188px; height:auto; margin:0 0 -18px -8px; }
  .access { display:grid; grid-template-columns:1fr 1fr; gap:clamp(32px,5vw,86px); }
  .access article { display:flex; flex-direction:column; align-items:flex-start; }
  .method { display:flex; gap:10px; align-items:center; font-size:18px; font-weight:550; }
  .access h3 { margin-top:26px; font-size:clamp(36px,3.4vw,50px); }
  .access p { font-size:17px; margin:16px 0 26px; }
  .access .action { margin-top:auto; min-height:54px; }
  .pricing-head { display:flex; align-items:flex-end; justify-content:space-between; gap:18px; margin-bottom:36px; }
  .lead { font-size:18px; margin-top:16px; }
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
  .compare { background:var(--card); border-radius:26px; padding-inline:clamp(22px,2.7vw,42px); }
  .compare article {
    display:grid; grid-template-columns:1fr 1.15fr 1fr auto; align-items:center; gap:14px; min-height:130px;
    padding-block:24px;
  }
  .compare article+article { border-top:1px solid var(--rule); }
  .limits { display:grid; gap:4px; font-size:17px; }
  .limits span+span,.cost,.cost small { color:var(--muted); font-size:15px; }
  .cost { font-variant-numeric:tabular-nums; }
  .cost strong { display:inline-block; font-size:clamp(26px,2.3vw,34px); font-weight:610; line-height:1.18; letter-spacing:-.04em; color:var(--paper); animation:amount .28s ease-out; }
  .cost small { display:block; margin-top:3px; }
  @keyframes amount { from { opacity:.45; transform:translateY(3px); } }
  .compare .action { min-height:52px; }
  .compare article:not(.standard) .action { background:var(--control); }
  .catalog { display:flex; flex-wrap:wrap; align-items:center; gap:20px; min-height:12rem; }
  .custom-plan { background:var(--card); margin-top:12px; border-radius:22px; }
  summary { display:flex; align-items:center; gap:16px; padding:26px clamp(22px,2.7vw,42px); list-style:none; border-radius:22px; transition:background-color .18s; }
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
  aside { margin-top:34px; display:grid; grid-template-columns:32% 1fr; gap:4px 6%; align-items:start; }
  aside h3 { font-size:20px; letter-spacing:-.02em; line-height:1.4; }
  aside p { grid-area:1/2/3/3; line-height:1.6; }
  aside .inline { justify-self:start; }
  .faq { display:grid; grid-template-columns:32% 1fr; grid-template-rows:auto 1fr; gap:18px 6%; }
  .support { align-self:start; justify-self:start; }
  .support img { width:54px; height:auto; margin-right:4px; }
  .answers { grid-area:1/2/3/3; border-radius:24px; align-self:start; background:var(--card); padding-inline:clamp(20px,2.2vw,34px); }
  .answers article+article { border-top:1px solid var(--rule); }
  .answers button {
    display:flex; align-items:center; justify-content:space-between; width:100%; padding:24px 0;
    gap:16px; text-align:left; font-size:clamp(17px,1.35vw,21px); font-weight:550; letter-spacing:-.022em; line-height:1.35;
  }
  .answers span { color:var(--muted); }
  .answers p { padding:0 4% 24px 0; font-size:17px; line-height:1.55; }
  footer { position:relative; isolation:isolate; }
  footer::before { left:12%; height:380px; width:1024px; top:auto; bottom:0; transform:translateX(-50%) rotate(180deg); opacity:.37; }
  .directory { display:grid; grid-template-columns:38% 34% 1fr; align-items:start; }
  .signoff { display:flex; flex-direction:column; gap:26px; align-items:flex-start; }
  .signoff .action { min-height:50px; font-size:15px; padding-inline:21px; }
  .directory nav { display:flex; flex-direction:column; align-items:start; }
  .directory nav a,.meta a { display:inline-flex; min-height:40px; align-items:center; color:#bcc4d4; transition:color .2s; }
  .meta { display:flex; justify-content:space-between; align-items:center; margin-top:42px; padding-bottom:30px; gap:6px; flex-wrap:wrap; }
  .meta small,.meta a { color:var(--muted); font-size:14px; }

  @media (hover:hover) {
    .links a:hover,.directory nav a:hover,.meta a:hover,.inline:hover,.support:hover,
    .period-control button:hover,.custom-period button:hover,.answers button:hover span { color:white; }
    .action:hover,.login:hover,.device-count button:enabled:hover,.quota-options button:not(.active):hover { filter:brightness(1.16); }
    .action.primary:hover { filter:brightness(1.07); }
    .action:hover :global(.arc-icon),.inline:hover :global(.arc-icon) { transform:translateX(2px); }
    .custom-plan:not([open]) summary:hover { background:var(--raised); }
  }
  .action:active,.login:active,.device-count button:enabled:active,.quota-options button:active { transform:scale(.97); }

  @media (max-width:1150px) {
    .landing { --gutter:5vw; }
    .links a { padding-inline:10px; font-size:14px; }
    .bar .brand { font-size:22px; gap:6px; }
    .login { font-size:14px; padding-inline:15px; }
    .opening p { font-size:18px; margin:22px 0 26px; }
    .platforms { padding-bottom:2%; gap:20px; font-size:15px; }
    .access p { font-size:16px; }
    .trial,.faq,aside { gap:16px 4%; }
    .custom-layout { gap:6%; padding:28px; }
  }
  @media (max-width:960px) {
    .landing { --gutter:4.6vw; }
    .bar,.scrolled .bar { display:flex; height:72px; }
    .login { margin-left:auto; }
    .menu { display:grid; width:44px; height:44px; margin:0 -8px 0 7px; align-content:center; justify-content:center; gap:6px; }
    .menu span { background:var(--paper); height:2px; width:21px; transition:transform .26s var(--spring); border-radius:4px; }
    .expanded .menu span:first-child { transform:translateY(4px) rotate(45deg); }
    .expanded .menu span+span { transform:translateY(-4px) rotate(-45deg); }
    .lens,.links { display:none; }
    .expanded .links {
      display:grid; position:absolute; inset:100% var(--gutter) auto auto;
      width:min(340px,100% - var(--gutter)*2); padding:7px; border-radius:24px;
      background:var(--card); box-shadow:var(--edge),0 18px 56px #0009; animation:arrive .2s ease-out;
    }
    .links a { height:48px; padding-inline:17px; font-size:16px; }
    .links [aria-current] { background:var(--lens); }
    .intro { padding-top:98px; }
    .opening { padding-block:4%; }
    h1 { font-size:5.95vw; }
    .opening p { font-size:17px; max-width:94%; }
    .terms { font-size:14px; }
    .action { font-size:15px; padding-inline:20px; min-height:52px; gap:7px; }
    .actions { gap:8px; }
    .platforms { font-size:14px; justify-content:space-between; max-width:380px; gap:6px; padding:16px 5% 0 0; }
    .platforms span { flex-direction:column; gap:6px; }
    .trial { grid-template-columns:1fr; gap:24px; }
    .gift { flex-direction:row; align-items:center; justify-content:space-between; }
    .gift img { width:124px; margin:0; }
    .access { gap:6%; }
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
    .directory { grid-template-columns:40% 32% 1fr; font-size:15px; }
  }
  @media (max-width:720px) {
    .landing { --gutter:clamp(16px,5vw,30px); --space:76px; }
    .bar,.scrolled .bar { height:68px; }
    .bar .brand { font-size:21px; }
    .bar .brand img { width:27px; height:26px; }
    .login { min-height:42px; gap:6px; padding-inline:14px; font-size:13px; }
    .menu { margin-left:3px; }
    .hero::before { --center:50%; --width:150vw; background-position:center top; height:min(86vw,410px); opacity:.68; }
    .intro { grid-template-columns:100%; grid-template-rows:auto; text-align:center; justify-items:center; padding-top:110px; }
    .opening { padding:0; }
    h1 { font-size:clamp(36px,10.65vw,60px); margin:0; line-height:1.06; letter-spacing:-.046em; }
    .opening p { font-size:clamp(16px,4.2vw,18px); margin:18px auto 23px; max-width:23em; text-wrap:balance; }
    .actions { justify-content:center; gap:9px; }
    .actions .action { min-height:52px; }
    .terms { margin-top:13px; font-size:13px; }
    .intro picture { grid-area:auto; width:min(92%,380px); margin:30px 0 22px; }
    .platforms { width:min(100%,440px); gap:4px; padding:0; }
    .platforms span { font-size:13px; flex-direction:column; gap:8px; }
    .landing :global(h2) { font-size:clamp(32px,8.6vw,42px); }
    .gift img { width:30%; max-width:115px; }
    .access { grid-template-columns:1fr; gap:24px; }
    .access article { display:grid; grid-template-columns:1fr auto; gap:12px; align-items:center; }
    .access article+article { border-top:1px solid var(--rule); padding-top:24px; }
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
    .support img { width:46px; }
    .directory { grid-template-columns:1fr auto; gap:20px 12px; }
    .signoff { grid-column:1/-1; flex-direction:row; gap:12px; align-items:center; justify-content:space-between; }
    .signoff .brand { font-size:21px; gap:7px; }
    .signoff .brand img { width:27px; height:26px; }
    .signoff .action { min-height:46px; font-size:14px; padding-inline:16px; }
    .signoff .action :global(.arc-icon) { display:none; }
    .directory nav a { min-height:44px; }
    .meta { margin-top:24px; flex-direction:column; align-items:flex-start; gap:0; padding-bottom:22px; }
  }
  @media (max-width:374px) {
    .bar .brand { font-size:19px; }
    .login { padding-inline:12px; }
    .login :global(.arc-icon) { display:none; }
    .actions .action { padding-inline:15px; font-size:14px; }
    .opening p { font-size:clamp(14.5px,4.52vw,16px); }
    .period-control button,.custom-period button,.quota-options button { font-size:12px; }
    .cost,.cost small { font-size:12px; }
    .compare { padding-inline:13px; }
    .compare h3,.cost strong { font-size:18px; }
    .limits,.limits span+span { font-size:13px; }
    .compare .action { padding-inline:12px; }
    .custom-layout { padding:20px 12px; }
    .directory { font-size:14px; }
    .signoff .brand { font-size:19px; }
  }
  @media (prefers-reduced-motion:reduce) {
    :global(html.landing-document) { scroll-behavior:auto; }
    .landing :global(*),.period-control::before,.custom-period::before { transition:none !important; animation:none !important; }
  }
</style>
