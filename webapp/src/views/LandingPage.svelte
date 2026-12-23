<script>
  import { onMount, tick } from 'svelte'
  import { slide } from 'svelte/transition'
  import { fetchPublicConfig } from '../lib/api.js'
  import ArcIcon from '../components/ArcIcon.svelte'
  import DeviceIcon from '../components/DeviceIcon.svelte'
  import { daysWord } from '../lib/format.js'

  import LandingTour from '../components/LandingTour.svelte'
  // Night lights and cloud textures adapted from NASA Earth Observatory.
  // https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps/
  // https://science.nasa.gov/earth/earth-observatory/the-blue-marble-true-color-global-imagery-at-1km-resolution/
  import horizon from '../assets/orbit/horizon.webp'
  import dawn from '../assets/orbit/dawn.webp'
  import limb from '../assets/orbit/limb.webp'

  const base = import.meta.env.BASE_URL
  const productNames = { economy: 'Эконом', standard: 'Стандарт', family: 'Семейный' }
  const devices = [
    { id: 'iphone', label: 'iPhone / iPad', icon: 'apple' },
    { id: 'android', label: 'Android', icon: 'android' },
    { id: 'windows', label: 'Windows', icon: 'windows' },
    { id: 'linux', label: 'Linux', icon: 'linux' },
  ]

  const navigation = [
    ['apps','Как работает'], ['subscription','Пробный доступ'],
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
  let activeSection = ''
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
    const updateScroll = () => {
      scrolled = scrollY > 36
      const sections = [...document.querySelectorAll('[data-nav-section]')]
      const current = sections.reverse().find(section => section.getBoundingClientRect().top <= innerHeight * .35)
      activeSection = current?.id || ''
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
      cancelAnimationFrame(scrollFrame)
      motion.removeEventListener('change', changeMotion)
      clearTimeout(quoteTimer)
      quoteRequest?.abort()
      document.documentElement.classList.remove('landing-document')
    }
  })
</script>

<svelte:head>
  <meta name="theme-color" content="#05070d" />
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
      <nav class="links" aria-label="Основная навигация" id="sections">
        {#each navigation as [id,title]}
          <a aria-current={activeSection===id?'location':undefined} href={'#'+id} on:click={() => menuOpen=false}>{title}</a>
        {/each}
      </nav>
      <a class="login" href="/app" on:click={() => track('landing_cabinet_click',{place:'nav'})}>
        Личный кабинет <ArcIcon name="external" size={17} />
      </a>
      <button class="menu" aria-label={menuOpen?'Закрыть меню':'Открыть меню'} aria-controls="sections"
        bind:this={menuButton} aria-expanded={menuOpen} on:click={toggleMenu}><span></span><span></span></button>
    </div>
  </header>

  <main id="main">
    <section class="hero" id="top" aria-labelledby="headline">
      <picture aria-hidden="true">
        <source media="(max-width: 720px)" srcset={dawn} />
        <img src={horizon} width="2560" height="1472" fetchpriority="high" alt="" />
      </picture>
      <div class="wrap intro">
        <div class="opening">
          <h1 id="headline">Один VPN для<br />всех устройств</h1>
          <p>Подключите телефон и компьютер по&nbsp;одной ссылке. Управляйте подпиской на&nbsp;сайте или&nbsp;в&nbsp;Telegram.</p>
          <div class="actions">
            <a class="action primary" href="/app" on:click={() => track('landing_cabinet_click',{place:'hero'})}>
              Начать бесплатно <ArcIcon name="arrow" size={21} />
            </a>
            <a class="action quiet" href="#tariffs"><span>Смотреть&nbsp;</span>тарифы</a>
          </div>
          <div class="terms">
            {#if best}От {price(best.monthly_rub)} в месяц при оплате за {term(best.period_months)}
            {:else}Первый день на сайте бесплатно, без карты{/if}
          </div>
        </div>
        <div class="platforms" aria-label="Поддерживаемые платформы">
          {#each devices as device}
            <span><DeviceIcon name={device.icon} size={22} />{device.label}</span>
          {/each}
        </div>
      </div>
    </section>

    <div class="wrap">
      <LandingTour />
      <section id="subscription" data-nav-section aria-labelledby="trial-title" class="trial block">
        <h2 id="trial-title">Попробуйте <br />на своей сети</h2>
        <div class="access">
          <article>
            <div class="method"><ArcIcon name="telegram" size={26}/>Через Telegram</div>
            <h3>{telegramTrialDays>0 ? telegramTrialDays+' '+daysWord(telegramTrialDays)+' бесплатно' : 'Бот ArcVPN'}</h3>
            <p>{#if telegramTrialDays>0}Включено 5 ГБ трафика обхода. {/if}Бот поможет выбрать приложение и подключить подписку.</p>
            {#if config.bot_url}
              <a class="inline" href={config.bot_url} target="_blank" rel="noopener" on:click={() => track('landing_trial_click',{channel:'bot'})}>
                Попробовать в боте <ArcIcon name="external" size={18}/>
              </a>
            {:else if !loading}
              <button class="inline" on:click={loadPublicData}>Обновить ссылку</button>
            {/if}
          </article>
          <article>
            <div class="method"><ArcIcon name="email" size={26}/>На сайте</div>
            <h3>1 день бесплатно</h3>
            <p>Вход по почте, карта не нужна. Можно добавить 7&nbsp;дней за 10&nbsp;₽ с отдельным согласием на автопродление «Стандарта»{renewal?' за '+price(renewal.price_rub)+' в месяц':''}.</p>
            <a class="inline" href="/app" on:click={() => track('landing_trial_click',{channel:'site'})}>
              Попробовать на сайте <ArcIcon name="arrow" size={18}/>
            </a>
          </article>
        </div>
      </section>
    </div>

    <section class="pricing block" id="tariffs" data-nav-section aria-labelledby="pricing-title">
      <div class="wrap">
        <div class="pricing-head">
          <h2 id="pricing-title">Тарифы</h2>
          <div class="period-control" style:--period-index={periods.indexOf(selectedPeriod)} role="group" aria-label="Срок подписки">
            {#each periods as month}
              <button aria-pressed={selectedPeriod===month} on:click={() => selectedPeriod=month}>
                {month} {month===1?'месяц':'мес.'}
              </button>
            {/each}
          </div>
        </div>
        <p class="lead">Основной трафик безлимитный на всех тарифах.</p>
        {#if periodTariffs.length}
          <div class="compare">
            {#each ['economy','standard','family'] as code}
              {@const plan = periodTariffs.find(item => item.product_code === code)}
              {#if plan}
                <article>
                  <h3>{productNames[code]}</h3>
                  <div class="limits">
                    <span>{plan.device_limit} {deviceWord(plan.device_limit)}</span>
                    <span>{plan.lte_quota_gb ? plan.lte_quota_gb+' ГБ обхода' : 'Без обхода'}</span>
                  </div>
                  <div class="cost">
                    {#key selectedPeriod}<strong>{price(plan.monthly_rub)}</strong>{/key} / мес.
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
          <div>
            <h3>Что такое трафик обхода?</h3>
            <a href="#tariffs" class="inline">Выбрать тариф с обходом <ArcIcon name="arrow" size={18}/></a>
          </div>
          <p>Для обычных локаций и «Автовыбора» лимита нет. Специальные профили для сложных сетей расходуют отдельный запас гигабайтов. Когда он закончится, можно докупить трафик или продолжить пользоваться обычными локациями.</p>
          <p>Доступность зависит от сети, устройства и характера ограничений.</p>
        </aside>
      </div>
    </section>

    <section id="faq" data-nav-section class="wrap block faq" aria-labelledby="faq-title">
      <div>
        <h2 id="faq-title">Вопросы<br />и ответы</h2>
        {#if config.support_url}
          <a class="inline" href={config.support_url}>Написать в поддержку <ArcIcon name="external" size={18}/></a>
        {/if}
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

    <section class="closing">
      <img src={limb} alt="" width="2304" height="912" loading="lazy" decoding="async" />
      <div class="wrap">
        <h2>Начните с одного дня</h2>
        <p>Попробуйте ArcVPN бесплатно. Для входа нужна только почта.</p>
        <a class="action primary" href="/app">Личный кабинет <ArcIcon name="arrow" size={20}/></a>
        <a class="action quiet" href="#tariffs">Тарифы</a>
      </div>
    </section>
  </main>

  <footer class="wrap">
    <div class="directory">
      <a class="brand" href="#top" aria-label="ArcVPN — в начало">
        <img src={base+'assets/arc-flow/arc-logo.svg'} width="32" height="30" alt=""/>ArcVPN
      </a>
      <nav aria-label="Разделы сайта">
        <a href="#top">Главная</a>
        {#each navigation as [id,title]}<a href={'#'+id}>{title}</a>{/each}
      </nav>
      <nav aria-label="Управление и помощь">
        <a href="/app">Личный кабинет</a>
        {#if config.bot_url}<a href={config.bot_url} target="_blank" rel="noopener">Telegram-бот</a>{/if}
        {#if config.support_url}<a href={config.support_url}>Поддержка</a>{/if}
        {#if config.status_url}<a href={config.status_url}>Статус сервиса</a>{/if}
      </nav>
      <nav aria-label="Сообщество">
        {#each [['channel','Telegram'],['instagram','Instagram'],['tiktok','TikTok']] as [channel,title]}
          {#if config[channel+'_url']}
            <a href={config[channel+'_url']} target="_blank" rel="noopener" on:click={() => track('landing_social_click',{channel})}>{title}</a>
          {/if}
        {/each}
      </nav>
    </div>
    <div class="meta">
      <small>© {new Date().getFullYear()} ArcVPN · Арк ВПН</small>
      <small>Снимки Земли — NASA Earth Observatory</small>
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
    background:#05070d;
    scroll-padding-top:80px;
    scroll-behavior:smooth;
  }
  :global(.landing-document body) { overscroll-behavior-y:auto; background:#05070d; }
  :global(.landing-document #app) { max-width:none; overflow:clip; }
  .landing {
    --ink:#05070d;
    --paper:#f7f9ff;
    --muted:#a9b3c5;
    --accent:#396fff;
    --link:#96baff;
    --rule:#ffffff24;
    --gutter:clamp(28px,7vw,138px);
    --space:clamp(84px,8.2vw,138px);
    font-family:'Inter Variable',-apple-system,BlinkMacSystemFont,Arial,sans-serif;
    font-weight:420;
    background:var(--ink);
    color:var(--paper);
    letter-spacing:-.02em;
    line-height:1.55;
    font-synthesis:none;
  }
  .wrap { width:min(1280px,100% - var(--gutter)*2); margin-inline:auto; }
  .block { padding-block:var(--space); }
  .landing :global(h2), h1, h3 { line-height:1.06; font-weight:545; letter-spacing:-.055em; text-wrap:balance; }
  .landing :global(h2) { font-size:clamp(36px,4.2vw,64px); }
  h3 { font-size:clamp(24px,2.1vw,34px); }
  p { color:var(--muted); text-wrap:pretty; }
  a,button,summary { font:inherit; letter-spacing:inherit; color:inherit; touch-action:manipulation; cursor:pointer; }
  .landing :global(:focus-visible) { outline:3px solid #b2d2ff; outline-offset:4px; }
  .skip { position:fixed; z-index:12; left:12px; top:10px; padding:12px; background:#15264d; transform:translateY(-160%); }
  .skip:focus { transform:none; }
  header { position:fixed; inset:0 0 auto; z-index:10; transition:background .22s; }
  header.scrolled,header.expanded { background:#05070ded; backdrop-filter:blur(16px); }
  .bar { height:92px; display:flex; align-items:center; justify-content:space-between; transition:height .25s; }
  .scrolled .bar { height:72px; }
  .brand { display:inline-flex; align-items:center; gap:9px; font-size:25px; letter-spacing:-.056em; font-weight:680; }
  .brand img { object-fit:contain; }
  .links { display:flex; align-items:center; gap:clamp(24px,2.6vw,46px); }
  .links a, .login { display:flex; align-items:center; min-height:44px; font-weight:510; font-size:15px; letter-spacing:-.025em; }
  .links a { color:#c6cddd; transition:color .2s; }
  .links [aria-current] { color:#fff; }
  .links a { position:relative; }
  .links a::after {
    content:''; position:absolute; height:2px; left:0; right:0; bottom:3px;
    background:var(--link); transform:scaleX(0); transition:transform .24s;
  }
  .links a[aria-current]::after { transform:none; }
  .login { gap:8px; padding:0 19px; border-radius:28px; background:#f6f8ff; color:#0a0c12; transition:background .18s; }
  .menu { display:none; }
  .hero { position:relative; isolation:isolate; overflow:hidden; }
  .hero picture {
    position:absolute; inset:0; z-index:-1;
  }
  .hero img { display:block; width:100%; height:100%; object-fit:cover; object-position:50% 50%; }
  .intro {
    min-height:clamp(720px,57.5vw,1000px);
    display:flex; flex-direction:column; justify-content:center;
    padding-block:130px 146px; position:relative;
  }
  h1 {
    font-size:clamp(64px,6.12vw,106px);
    line-height:1.015; letter-spacing:-.061em; margin-left:-.047em;
    font-weight:555;
  }
  .opening p { font-size:clamp(18px,1.42vw,22px); max-width:23em; line-height:1.5; margin-top:28px; color:#bbc4d7; }
  .actions { margin-top:38px; display:flex; align-items:center; gap:12px; }
  .action {
    display:inline-flex; align-items:center; justify-content:center; gap:12px;
    border-radius:32px; min-height:54px; padding:0 26px; font-weight:550;
    font-size:16px; line-height:1.18; letter-spacing:-.027em;
    background:#202633; transition:background .2s,transform .15s;
  }
  .primary { color:white; background:#2b5fe9; }
  .actions .quiet { gap:0; }
  .quiet { background:transparent; color:#e4e9f5; padding:0 18px; }
  .terms { color:#aab5cb; font-size:14px; margin-top:18px; min-height:1.55em; }
  .platforms {
    position:absolute; inset:auto 0 7.5%;
    display:flex; align-items:center; gap:clamp(18px,2vw,31px);
    font-size:15px; color:#d5dcea; font-weight:485;
  }
  .platforms span { display:inline-flex; align-items:center; gap:8px; }
  .trial { border-top:1px solid var(--rule); display:grid; grid-template-columns:37% 1fr; gap:4%; }
  .access { display:grid; grid-template-columns:1fr 1.07fr; gap:clamp(24px,3vw,58px); }
  .access article { display:flex; flex-direction:column; align-items:flex-start; }
  .method { display:flex; gap:9px; align-items:center; font-size:16px; margin-bottom:24px; }
  .access h3 { font-weight:540; letter-spacing:-.047em; }
  .access p { margin:16px 0 26px; }
  .inline { display:inline-flex; align-items:center; justify-content:flex-start; gap:8px; font-weight:530; color:var(--link); min-height:44px; margin-top:auto; }
  .inline :global(.arc-icon),.action :global(.arc-icon) { transition:transform .2s; }
  .pricing { background:#0d1018; }
  .pricing-head { display:flex; align-items:center; justify-content:space-between; gap:25px; }
  .lead { font-size:18px; margin-top:15px; }
  .period-control,.custom-period {
    display:grid; grid-template-columns:repeat(4,1fr); isolation:isolate;
    position:relative; border-radius:28px; padding:4px; background:#1b202b;
  }
  .period-control::before,.custom-period::before {
    content:''; position:absolute; z-index:-1; inset:4px auto 4px 4px; width:calc((100% - 8px)/4);
    transform:translateX(calc(var(--period-index)*100%)); background:#343d50; border-radius:inherit;
    transition:transform .25s cubic-bezier(.24,.76,.26,1);
  }
  .period-control button,.custom-period button { font-size:15px; min-height:42px; min-width:88px; padding:0 9px; color:#bbc3d2; }
  [aria-pressed=true]:is(.period-control button,.custom-period button) { color:white; font-weight:550; }
  .compare,.catalog { margin-top:56px; }
  .compare article {
    border-top:1px solid var(--rule); display:grid; align-items:center;
    grid-template-columns:1.25fr 1fr 1fr auto; padding:34px 0; gap:20px;
  }
  .compare article:last-child { border-bottom:1px solid var(--rule); }
  .compare h3 { font-size:clamp(26px,2.5vw,38px); }
  .limits { display:grid; gap:3px; }
  .limits span+span,.cost { color:var(--muted); }
  .cost { font-size:15px; font-variant-numeric:tabular-nums; }
  .cost strong { display:inline-block; color:var(--paper); font-size:28px; line-height:1.2; font-weight:555; letter-spacing:-.05em; }
  .cost small { display:block; font-size:14px; margin-top:3px; }
  .compare .action { min-height:48px; }
  .catalog .inline { margin-right:20px; }
  .custom-plan { background:#171d29; margin-top:28px; border-radius:22px; }
  summary { display:flex; align-items:center; gap:16px; padding:25px 32px; list-style:none; }
  summary::-webkit-details-marker { display:none; }
  .plan-question { color:#c0c9da; }
  .plan-toggle { margin-left:auto; display:flex; align-items:center; gap:10px; font-weight:560; }
  summary i,.answers span { display:flex; transition:transform .23s; }
  details[open] i,.answers [aria-expanded=true] span { transform:rotate(-90deg); }
  .custom-layout { border-top:1px solid var(--rule); display:grid; grid-template-columns:minmax(0,1.5fr) minmax(270px,1fr); gap:8%; padding:38px 42px; }
  fieldset { border:0; min-width:0; }
  legend,label { font-size:17px; font-weight:540; }
  .custom-period,.quota-options { margin-top:14px; }
  .custom-period { background:var(--ink); }
  .custom-period button { min-width:0; }
  .device-range { display:grid; grid-template-columns:1fr auto; align-items:center; row-gap:14px; margin:30px 0; }
  .device-count { display:flex; align-items:center; text-align:center; }
  .device-count button { width:42px; height:42px; background:#303949; border-radius:50%; font-size:22px; }
  .device-count button:disabled { opacity:.4; cursor:default; }
  .device-count output { min-width:50px; font-size:18px; }
  input[type=range] {
    grid-column:1/-1; width:100%; height:32px; appearance:none; cursor:pointer;
    background:linear-gradient(to right,var(--accent) var(--progress),#3b465b var(--progress)) center / 100% 6px no-repeat;
  }
  input::-webkit-slider-thumb { appearance:none; border-radius:50%; width:24px; height:24px; background:white; }
  input::-moz-range-thumb { border:0; border-radius:50%; width:24px; height:24px; background:white; }
  .quota-options { display:flex; gap:8px; flex-wrap:wrap; }
  .quota-options button { min-height:44px; padding:0 18px; color:#c9d1df; background:#252d3b; border-radius:28px; font-size:15px; }
  .quota-options button.active { background:#e9efff; color:var(--ink); }
  .custom-result { align-self:center; }
  dl { margin:26px 0; display:grid; gap:10px; }
  dl div { display:flex; justify-content:space-between; gap:8px; }
  dt { color:var(--muted); }
  .quote { border-top:1px solid var(--rule); display:flex; flex-wrap:wrap; align-items:baseline; gap:12px; padding-top:18px; min-height:75px; margin-bottom:18px; }
  .quote strong { font-size:34px; font-weight:560; letter-spacing:-.04em; }
  .quote small { font-size:15px; color:var(--muted); }
  .quote button { color:var(--link); min-height:44px; }
  .custom-result a { width:100%; }
  aside { margin-top:52px; display:grid; grid-template-columns:1fr 1.7fr; column-gap:6%; }
  aside h3 { font-size:22px; letter-spacing:-.035em; line-height:1.3; }
  aside p { grid-column:2; font-size:15px; }
  aside p+p { margin-top:8px; }
  .faq { display:grid; grid-template-columns:37% 1fr; gap:4%; }
  .faq .inline { margin-top:24px; }
  .answers article { border-top:1px solid var(--rule); }
  .answers article:last-child { border-bottom:1px solid var(--rule); }
  .answers h3 { font-weight:490; font-size:clamp(18px,1.53vw,23px); letter-spacing:-.03em; line-height:1.35; }
  .answers button { display:flex; text-align:left; justify-content:space-between; align-items:center; gap:22px; width:100%; padding:26px 0; }
  .answers span { color:var(--muted); }
  summary i,.answers span { transform:rotate(90deg); }
  aside .inline { margin-top:10px; font-size:15px; }
  .answers p { padding:0 6% 27px 0; max-width:650px; line-height:1.6; }
  .closing {
    position:relative; isolation:isolate; overflow:hidden; text-align:center;
    padding:clamp(28px,5vw,84px) 0 clamp(230px,20vw,410px);
  }
  .closing img {
    width:100%; height:max(39.58vw,428px); object-fit:cover; object-position:center bottom; z-index:-1;
    position:absolute; bottom:0; left:0;
  }
  @keyframes sunrise { from { translate:0 12%; opacity:.55; } to { translate:0 0; opacity:1; } }
  @keyframes price-in { from { opacity:.58; transform:translateY(3px); } to { opacity:1; transform:none; } }
  @media (prefers-reduced-motion:no-preference) {
    .hero picture { animation:orbit-in 1.4s cubic-bezier(.17,.68,.26,1) both; }
    .cost strong { animation:price-in .25s ease-out; }
    @supports (animation-timeline:view()) {
      .closing img { animation:sunrise linear both; animation-timeline:view(); animation-range:entry 0% entry 90%; }
    }
  }
  .closing p { margin:18px 0 32px; font-size:18px; }
  .closing .quiet { margin-left:12px; }
  .directory { display:grid; grid-template-columns:1.7fr repeat(3,1fr); gap:26px; align-items:start; padding:70px 0; }
  .directory nav { display:flex; flex-direction:column; align-items:flex-start; }
  .directory nav a { color:#c1cada; padding:8px 0; font-size:15px; }
  .meta { border-top:1px solid var(--rule); padding:28px 0 40px; display:flex; align-items:center; justify-content:space-between; color:var(--muted); font-size:14px; gap:16px; }
  small { font-size:inherit; }
  @keyframes orbit-in { from { transform:scale(1.035); opacity:.58; } to { transform:none; opacity:1; } }
  @media(hover:hover) {
    .links a:hover,.directory nav a:hover,.meta a:hover,.inline:hover,.period-control button:hover,.custom-period button:hover { color:white; }
    .inline:hover :global(.arc-icon),.action:hover :global(.arc-icon) { transform:translateX(3px); }
    .action:hover, .device-count button:enabled:hover,.quota-options button:not(.active):hover { background:#38445b; }
    .action.primary:hover { background:#3469fa; }
    .action.quiet:hover { background:#ffffff10; }
    .login:hover { background:#d6e2fc; }
    .answers button:hover span, summary:hover .plan-toggle { color:var(--link); }
  }
  .action:active,.login:active { transform:scale(.98); }
  @media(min-width:1740px) {
    .hero picture { mask-image:linear-gradient(#000 78%,transparent); }
    .intro { min-height:min(56vw,1140px); }
    .hero img { object-position:50% 38%; }
  }
  @media(max-width:1150px) {
    .landing { --gutter:5vw; }
    .links { gap:22px; }
    .links a,.login { font-size:14px; }
    .intro { min-height:675px; }
    .hero img { object-position:36% center; }
    .trial { grid-template-columns:1fr; gap:48px; }
    .trial br { display:none; }
    .access { gap:8%; }
    .opening p { max-width:21em; }
    .platforms { font-size:14px; }
  }
  @media(max-width:960px) {
    .bar,.scrolled .bar { height:70px; }
    .links {
      display:none; position:absolute; top:100%; right:0; left:0; padding:4px var(--gutter) 20px;
      background:#080b13; box-shadow:0 20px 34px #0005;
    }
    header.expanded { background:#080b13; box-shadow:0 0 0 100vmax #02061196; }
    .expanded .links { display:block; max-height:calc(100dvh - 70px); overflow:auto; }
    .links a::after { display:none; }
    .links a { font-size:18px; min-height:56px; border-top:1px solid var(--rule); }
    .login { margin-left:auto; }
    .menu { display:grid; align-content:center; justify-items:center; gap:6px; height:46px; width:46px; margin-right:-9px; margin-left:12px; }
    .menu span { background:var(--paper); width:23px; height:2px; border-radius:4px; transition:transform .2s; }
    .expanded .menu span:first-child { transform:translateY(4px) rotate(45deg); }
    .expanded .menu span:last-child { transform:translateY(-4px) rotate(-45deg); }
    .intro { min-height:660px; }
    h1 { font-size:clamp(51px,6.6vw,64px); }
    .opening p { font-size:17px; }
    .hero img { object-position:29% 50%; }
    .platforms { bottom:7%; }
    .action { font-size:15px; min-height:50px; padding:0 20px; }
    .faq { grid-template-columns:33% 1fr; }
    .compare article { gap:12px; grid-template-columns:1.1fr 1fr 1fr auto; }
    .compare .action { padding:0 16px; }
    .cost strong { font-size:24px; }
    .limits { font-size:15px; }
    .custom-layout { gap:5%; padding:26px; }
    .custom-period button { padding:0 5px; }
    .directory { grid-template-columns:1.1fr 1fr 1fr auto; }
  }
  @media(max-width:720px) {
    .landing { --gutter:clamp(19px,5.65vw,34px); --space:72px; }
    .brand { font-size:22px; gap:6px; }
    .brand img { width:27px; height:27px; }
    .login { padding:0 14px; min-height:40px; font-size:13px; gap:6px; }
    .menu { margin-left:6px; }
    .links a:focus-visible { outline-offset:-3px; }
    .intro { min-height:0; padding:128px 0 28px; }
    .hero picture { inset:auto 0 52px; height:auto; }
    .hero img { height:auto; aspect-ratio:1200/1100; mask-image:linear-gradient(transparent,#000 17%); }
    .opening { text-align:center; }
    h1 { font-size:clamp(40px,11.15vw,70px); letter-spacing:-.063em; line-height:1.045; }
    .opening p { font-size:clamp(16px,4vw,19px); line-height:1.48; margin:21px auto 0; max-width:24em; }
    .actions { margin-top:26px; justify-content:center; gap:6px; }
    .actions .action { white-space:nowrap; }
    .action { min-height:48px; font-size:15px; padding:0 18px; gap:8px; }
    .quiet { padding:0 12px; }
    .terms { font-size:13px; margin-top:14px; }
    .platforms { position:static; margin-top:78vw; justify-content:space-between; gap:0; font-size:13px; }
    .platforms span { flex-direction:column; gap:7px; }
    .landing :global(h2) { font-size:clamp(32px,8.85vw,46px); line-height:1.1; }
    .trial br { display:initial; }
    .trial { gap:36px; }
    .access { grid-template-columns:1fr; gap:30px; }
    .access article+article { border-top:1px solid var(--rule); padding-top:32px; }
    .access h3 { font-size:27px; }
    .access p { margin:10px 0; max-width:420px; }
    .method { margin-bottom:13px; }
    .pricing-head { display:contents; }
    .pricing .wrap { display:flex; flex-direction:column; }
    .pricing h2 { order:-3; }
    .lead { order:-2; font-size:16px; margin:12px 0 24px; }
    .period-control { order:-1; }
    .period-control button,.custom-period button { min-width:0; padding:0 2px; font-size:14px; }
    .compare,.catalog { margin-top:30px; }
    .compare article { grid-template-columns:1fr auto; align-items:center; gap:22px 10px; padding:27px 0; }
    .compare h3 { font-size:26px; }
    .limits { grid-column:1; grid-row:2; gap:1px; }
    .cost { grid-area:1/2; text-align:right; font-size:13px; }
    .cost strong { font-size:23px; }
    .cost small { font-size:13px; }
    .compare .action { min-height:44px; justify-self:end; }
    .custom-plan { border-radius:18px; }
    summary { padding:22px 18px; justify-content:space-between; }
    .plan-question { display:none; }
    .plan-toggle { margin-left:0; }
    .custom-layout { grid-template-columns:minmax(0,1fr); gap:34px; padding:22px 18px; }
    .quota-options { display:grid; grid-template-columns:repeat(3,1fr); gap:7px; }
    .quota-options button { padding:0 3px; font-size:14px; }
    dl { margin:18px 0; font-size:15px; }
    aside { display:flex; flex-direction:column; margin-top:36px; }
    aside div { display:contents; }
    aside .inline { order:1; }
    aside p { margin-top:10px; }
    .faq { grid-template-columns:1fr; gap:28px; }
    .faq .inline { margin-top:10px; }
    .answers button { padding:22px 0; }
    .answers p { font-size:15px; padding:0 0 24px; }
    .directory { grid-template-columns:1fr 1fr; padding:46px 0; gap:22px 12px; }
    .directory .brand,.directory nav:last-child { grid-column:1/-1; }
    .directory nav:last-child { flex-direction:row; gap:20px; flex-wrap:wrap; }
    .directory nav a { display:flex; align-items:center; min-height:44px; font-size:14px; }
    .meta { flex-direction:column-reverse; align-items:flex-start; gap:14px; font-size:13px; }
    .closing p { font-size:16px; }
    .closing img { height:327px; }
    .closing { padding-bottom:183px; }
    .closing .quiet { margin-left:0; }
  }
  @media(max-width:389px) {
    .actions .quiet span { display:none; }
    .actions .quiet { text-transform:capitalize; }
    .actions { gap:14px; }
  }
  @media(max-width:405px) {
    .actions .action { font-size:14px; padding:0 14px; }
    .actions .quiet { padding:0 7px; }
    .intro { padding-top:112px; }
    .actions .primary { padding-inline:18px; }
    .hero h1 { font-size:11.42vw; letter-spacing:-.057em; }
  }
  @media(max-width:359px) {
    .brand { font-size:19px; }
    .login { font-size:12px; padding:0 10px; }
    .actions .action { font-size:14px; padding:0 14px; }
    .actions .quiet { padding:0 3px; }
    .period-control button,.custom-period button,.quota-options button { font-size:12px; }
    .menu { margin-left:0; }
    .login :global(.arc-icon) { display:none; }
    .login { padding:0 14px; }
    .compare h3 { font-size:22px; }
    .compare .action { font-size:14px; padding:0 12px; }
    .limits { font-size:14px; }
    .custom-layout { padding:20px 12px; }
    .closing .action { padding:0 12px; font-size:14px; }
    .platforms { font-size:12px; }
  }
  @media(prefers-reduced-motion:reduce) {
    :global(html.landing-document) { scroll-behavior:auto; }
    .landing :global(*),.links a::after,.period-control::before,.custom-period::before { transition:none; animation:none; }
  }
</style>
