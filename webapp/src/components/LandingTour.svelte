<script>
  import { onMount } from 'svelte'
  import plan from '../assets/landing/pass.webp'
  import install from '../assets/setup/install.webp'
  import connect from '../assets/setup/connect.webp'
  import LandingPlatformIcons from './LandingPlatformIcons.svelte'

  const platforms = [
    { icon:'windows', label:'Windows', install:'Выберите Windows в кабинете и скачайте Happ или INCY по ссылке для компьютера.' },
    { icon:'linux', label:'Linux', install:'Выберите Linux в кабинете и установите Happ или INCY для своего дистрибутива.' },
    { icon:'android', label:'Android', install:'Выберите Android в кабинете. Установите Happ или INCY из Google Play.' },
    { icon:'apple', label:'iOS', install:'Выберите iPhone или iPad в кабинете. Установите Happ или INCY из App Store.' },
  ]
  let selected = -1
  let current = 0
  let start
  let sample
  let instructions
  let canRotate = false
  let paused = false
  let inView = false
  let timer
  let announcement = ''
  const interval = 6000
  $: playbackLabel = paused ? 'Продолжить смену шагов' : 'Приостановить смену шагов'
  $: steps = [
    { title:'Выберите подписку', image:plan, alt:'Варианты подписки ArcVPN',
      copy:'Войдите в кабинет по почте или через Telegram. Выберите пробный доступ или тариф и нажмите «Подключить VPN».' },
    { title:'Установите приложение', image:install, alt:'Загрузка приложения',
      copy:platforms[selected]?.install ?? 'Выберите свою систему выше, чтобы увидеть инструкцию по установке Happ или INCY.' },
    { title:'Включите VPN', image:connect, alt:'Кнопка подключения',
      copy:'Вернитесь в кабинет и импортируйте подписку. Откройте приложение и нажмите кнопку подключения.' },
  ]

  function schedule() {
    clearInterval(timer)
    if (!canRotate || paused || !inView || document.hidden || start) return
    timer = setInterval(() => {
      current = (current + 1) % steps.length
    }, interval)
  }

  function setPaused(value) {
    paused = value
    if (!paused) announcement = ''
    schedule()
  }

  function choose(index, message = '') {
    setPaused(true)
    current = index
    announcement = message
  }

  function choosePlatform(index) {
    selected = index
    choose(1, platforms[index].install)
  }

  function touch(point) {
    start = point
    schedule()
  }

  onMount(() => {
    if (!window.ResizeObserver || !window.IntersectionObserver) return
    // All expanded rows reserve the same space, including after font or width changes.
    const copies = [...instructions.querySelectorAll('.copy')]
    const measure = () => {
      const height = Math.max(...copies.map(copy => copy.getBoundingClientRect().height))
      instructions.style.setProperty('--copy-height', Math.ceil(height) + 'px')
    }
    const sizes = new ResizeObserver(measure)
    copies.forEach(copy => sizes.observe(copy))
    measure()

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const updateMotion = () => {
      canRotate = !motion.matches
      schedule()
    }
    const visible = new Set()
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (entry.intersectionRatio >= .55) visible.add(entry.target)
        else visible.delete(entry.target)
      }
      inView = visible.size === 2
      schedule()
    }, { threshold: .55, rootMargin: '-70px 0px 0px' })
    observer.observe(sample)
    observer.observe(instructions)
    document.addEventListener('visibilitychange', schedule)
    motion.addEventListener('change', updateMotion)
    updateMotion()

    return () => {
      clearInterval(timer)
      observer.disconnect()
      sizes.disconnect()
      document.removeEventListener('visibilitychange', schedule)
      motion.removeEventListener('change', updateMotion)
    }
  })

  function swipe(event) {
    if (!start || event.touches.length) return
    const end = event.changedTouches[0]
    const dx = end.clientX - start.clientX
    if (Math.abs(dx) > 44 && Math.abs(dx) > Math.abs(end.clientY - start.clientY)) {
      const next = (current + (dx > 0 ? -1 : 1) + steps.length) % steps.length
      choose(next, steps[next].title + '. ' + steps[next].copy)
    }
    touch(null)
  }
</script>

<section id="apps" data-nav-section aria-labelledby="apps-title">
  <h2 id="apps-title">Как подключиться</h2>
  <div class="platforms" role="group" aria-label="Выберите систему">
    <LandingPlatformIcons />
    {#each platforms as item,i}
      <button aria-pressed={selected===i} aria-controls="steps"
        on:focus={() => setPaused(true)} on:click={() => choosePlatform(i)}>
        <svg class={item.icon} width="36" height="36" fill="currentColor" aria-hidden="true">
          <use href={'#landing-'+item.icon} />
        </svg>
        <span>{item.label}</span>
      </button>
    {/each}
  </div>
  <div id="sample" bind:this={sample}>
    {#if canRotate}
      <button class="playback" on:click={() => setPaused(!paused)}
        aria-label={playbackLabel} title={playbackLabel} aria-controls="steps">
        <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
          {#if paused}
            <path d="M4 3.3a1 1 0 0 1 1.53-.85l7.5 4.7a1 1 0 0 1 0 1.7l-7.5 4.7A1 1 0 0 1 4 12.7z"/>
          {:else}
            <rect x="3" y="2" width="3.5" height="12" rx="1.25"/>
            <rect x="9.5" y="2" width="3.5" height="12" rx="1.25"/>
          {/if}
        </svg>
      </button>
    {/if}
    <div class="viewport"
      on:touchstart|passive={event => touch(event.touches.length===1 ? event.touches[0] : null)}
      on:touchcancel={() => touch(null)} on:touchend={swipe}>
      {#each steps as step,i}
        <img class:current={current===i} src={step.image} alt={step.alt} aria-hidden={current!==i}
          loading="lazy" decoding="async" width="540" height="405" />
      {/each}
    </div>
  </div>
  <div id="steps" bind:this={instructions} role="group" aria-label="Шаги подключения">
    {#each steps as step,i}
      <button aria-pressed={current===i} aria-controls="sample"
        on:focus={() => setPaused(true)} on:click={() => choose(i)}>
        <span class="number" aria-hidden="true">{i+1}</span>
        <span class="step">{step.title}</span>
        <span class="detail" aria-hidden={current!==i}><span class="copy">{step.copy}</span></span>
      </button>
    {/each}
  </div>
  <span class="sr" aria-live="polite" aria-atomic="true">{announcement}</span>
</section>

<style>
  section {
    display:grid; grid-template-columns:1fr 1fr; align-items:center;
    padding-top:clamp(46px,4vw,70px);
  }
  h2,.platforms { grid-column:1/-1; text-align:center; }
  button {
    background:none; cursor:pointer; padding:0; border:0; touch-action:manipulation;
    color:inherit; font:inherit; letter-spacing:inherit;
  }
  .platforms {
    display:grid; grid-template-columns:repeat(4,1fr);
    width:min(600px,100%); margin:clamp(24px,2.2vw,36px) auto 38px;
  }
  .platforms button {
    display:grid; justify-items:center; align-items:center; gap:12px; position:relative;
    font-weight:520; padding:8px 0 16px; font-size:17px; line-height:1.3;
  }
  .platforms button::after {
    content:''; position:absolute; bottom:0; height:3px; border-radius:3px;
    background:var(--accent); width:34px; transform:scaleX(0); transition:transform .28s var(--spring);
  }
  .platforms [aria-pressed=true]::after { transform:none; }
  .platforms svg { width:36px; height:36px; transition:transform .25s var(--spring); }
  .android { scale:1.2; translate:0 6%; }
  .apple { scale:.93; }
  .linux { scale:1.08; }
  #sample { position:relative; }
  .playback {
    position:absolute; z-index:1; right:4%; bottom:0; width:44px; height:44px;
    display:grid; place-items:center; color:var(--muted); border-radius:50%; transition:color .2s;
  }
  .playback::before {
    content:''; position:absolute; inset:5px; background:var(--card); border-radius:50%; z-index:-1;
  }
  .viewport { position:relative; touch-action:pan-y pinch-zoom; width:min(100%,500px); margin:auto; aspect-ratio:4/3; }
  img {
    display:block; width:100%; height:auto; position:absolute; inset:0;
    opacity:0; transform:translateY(12px) scale(.93);
    transition:transform .32s ease, opacity .2s ease;
  }
  img.current { opacity:1; transform:none; transition:transform .46s .1s cubic-bezier(.18,.8,.24,1), opacity .24s .1s; }
  #steps { max-width:475px; margin-left:6%; }
  #steps button {
    display:grid; text-align:left; grid-template-columns:auto 1fr; align-items:center;
    padding:17px 0; gap:0 18px; width:100%; color:var(--muted); transition:color .25s;
  }
  #steps [aria-pressed=true] { color:var(--paper); }
  .number {
    display:grid; place-items:center; width:36px; aspect-ratio:1; border-radius:50%;
    background:var(--card); font-weight:560; transition:background .28s;
  }
  [aria-pressed=true] .number { background:var(--accent); }
  .step { font-size:clamp(21px,1.8vw,28px); letter-spacing:-.034em; font-weight:570; line-height:1.18; }
  .detail {
    grid-column:2; height:0; overflow:hidden; opacity:0; color:var(--muted);
    transition:height .32s ease,opacity .2s; text-wrap:pretty;
  }
  .copy { display:block; padding-top:10px; }
  [aria-pressed=true] .detail { height:var(--copy-height,auto); opacity:1; }
  .sr { position:absolute; clip-path:inset(50%); width:1px; height:1px; overflow:hidden; }
  @media (hover:hover) {
    .platforms button:hover svg { transform:translateY(-3px); }
    .playback:hover,#steps button:hover { color:var(--paper); }
  }
  @media (max-width:960px) {
    #steps { margin-left:0; }
    #steps button { gap:0 12px; padding:12px 0; }
    .number { width:30px; font-size:14px; }
    .detail { font-size:15px; }
    .platforms { margin-bottom:22px; }
  }
  @media (max-width:720px) {
    section { grid-template-columns:1fr; }
    .platforms { margin:22px auto 0; max-width:420px; }
    .platforms button { gap:9px; font-size:clamp(12px,3.55vw,15px); padding:7px 0 12px; }
    .platforms svg { width:28px; height:28px; }
    .viewport { width:min(70vw,280px); }
    .playback { right:max(0px,50% - 168px); }
    #steps { width:min(100%,405px); margin:auto; }
    .step { font-size:clamp(18px,5vw,21px); }
  }
  @media (prefers-reduced-motion:reduce) {
    button,svg,.number,.detail,.platforms button::after,#steps button,img,img.current { transition:none; }
    .platforms button:hover svg { transform:none; }
  }
</style>
