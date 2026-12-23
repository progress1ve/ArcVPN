<script>
  import home from '../assets/landing/home.webp'
  import connect from '../assets/landing/connect.webp'
  import devices from '../assets/landing/devices.webp'

  const screens = [
    { title: 'Подписка', action: 'Откройте кабинет', image: home, alt: 'Главная кабинета со сроком подписки и остатком трафика',
      copy: 'Войдите по почте или через Telegram. Выберите пробный доступ или тариф. Срок подписки и остаток трафика видны на главной.' },
    { title: 'Настройка', action: 'Добавьте подписку', image: connect, alt: 'Выбор платформы для установки приложения',
      copy: 'Нажмите «Подключить VPN». Установите Happ или INCY по инструкции для своего устройства. Добавьте подписку и включите VPN.' },
    { title: 'Устройства', action: 'Подключите другие устройства', image: devices, alt: 'Список подключённых устройств с управлением свободными местами',
      copy: 'Используйте ту же ссылку на телефоне и компьютере. В кабинете можно переименовать устройство или освободить место для нового.' },
  ]
  let current = location.hash === '#steps' ? 1 : 0
  let start
  function swipe(event) {
    if (!start || event.touches.length) return
    const end = event.changedTouches[0]
    const dx = end.clientX - start.clientX
    if (Math.abs(dx) > 44 && Math.abs(dx) > Math.abs(end.clientY - start.clientY)) {
      current = (current + (dx > 0 ? -1 : 1) + screens.length) % screens.length
    }
    start = null
  }
</script>

<svelte:window on:hashchange={() => { if (location.hash === '#steps') current = 1 }} />

<section id="apps" data-nav-section aria-labelledby="apps-title">
  <h2 id="apps-title">Как подключиться</h2>
  <div class="choices" style:--slot={current} id="steps" role="group" aria-label="Экраны кабинета">
    {#each screens as screen, i}
      <button aria-pressed={i===current} aria-controls="sample" on:click={() => current=i}>
        <span class="number" aria-hidden="true">{i+1}</span>
        <span class="step">{screen.action}</span>
        <span class="short">{screen.title}</span>
        <span class="detail" aria-hidden={i!==current}><span>{screen.copy}</span></span>
      </button>
    {/each}
  </div>
  <div class="description" aria-live="polite">
    {#each screens as screen,i}
      <p class:current={current===i} aria-hidden={current!==i}>{screen.copy}</p>
    {/each}
  </div>
  <div class="sample" id="sample">
    <div class="viewport"
      on:touchstart|passive={event => start=event.touches.length===1 ? event.touches[0] : null}
      on:touchcancel={() => start=null} on:touchend={swipe}>
      {#each screens as screen,i}
        <img class:current={current===i} src={screen.image} alt={screen.alt} aria-hidden={current!==i}
          loading="lazy" decoding="async" width="780" />
      {/each}
    </div>
    <p class="caption">Пример личного кабинета</p>
  </div>
</section>

<style>
  section {
    display:grid; grid-template-columns:46% minmax(0,1fr); grid-template-rows:auto 1fr;
    column-gap:9%; align-items:start; margin-top:var(--space);
  }
  h2 { grid-column:2; margin:9% 0 34px; }
  .choices { grid-column:2; }
  button {
    display:grid; width:100%; grid-template-columns:auto 1fr; align-items:center;
    padding:13px 0; gap:0 16px; text-align:left; color:var(--muted);
    cursor:pointer; font:inherit; font-size:clamp(20px,1.66vw,25px);
    font-weight:550; letter-spacing:-.03em; transition:color .18s;
  }
  .number {
    display:grid; place-items:center; width:34px; height:34px; font-size:16px; border-radius:50%;
    background:var(--raised); transition:background-color .2s,transform .28s var(--spring);
  }
  button[aria-pressed=true] { color:white; }
  button[aria-pressed=true] .number { background:var(--accent); transform:scale(1.05); }
  .detail {
    grid-column:2; display:grid; grid-template-rows:0fr; opacity:0;
    transition:grid-template-rows .3s ease,opacity .22s ease,padding .3s ease;
    color:var(--muted); line-height:1.55; font-size:clamp(16px,1.3vw,19px);
    font-weight:420; letter-spacing:-.018em; max-width:25em;
  }
  .detail span { overflow:hidden; }
  button[aria-pressed=true] .detail { grid-template-rows:1fr; opacity:1; padding-block:12px 4px; }
  .description,.short { display:none; }
  .sample {
    grid-area:1/1/3/2; align-self:center;
    display:grid; justify-items:center; align-items:center;
    width:100%; aspect-ratio:1.04; border-radius:32px;
    background:linear-gradient(145deg,#222733,#13161e 70%);
    padding-top:6%; grid-template-rows:1fr auto;
  }
  .viewport {
    position:relative; width:70%; height:100%; touch-action:pan-y pinch-zoom;
    box-shadow:0 10px 32px #0005,0 0 0 1px #ffffff12;
    border-radius:26px; overflow:hidden; background:var(--ink);
  }
  img {
    position:absolute; inset:0; width:100%; height:100%; object-fit:contain; pointer-events:none; opacity:0;
    transform:translateY(7px); transition:opacity .24s,transform .4s cubic-bezier(.2,.8,.26,1);
  }
  img.current { opacity:1; transform:none; }
  .caption { font-size:14px; color:var(--muted); padding-block:14px 18px; }
  @media (hover:hover) { button:hover { color:white; } }
  @media (max-width:1100px) {
    section { column-gap:6%; }
    h2 { margin:2% 0 20px; }
    button { padding:10px 0; }
  }
  @media (max-width:960px) {
    button { font-size:18px; padding:8px 0; gap:0 10px; }
    .number { width:30px; height:30px; font-size:14px; }
    .sample { border-radius:24px; }
    .viewport { border-radius:18px; }
    .detail { font-size:15px; line-height:1.45; }
    .caption { font-size:12px; padding-block:10px 12px; }
  }
  @media (max-width:720px) {
    section { display:flex; flex-direction:column; align-items:stretch; }
    h2 { margin:0 0 24px; }
    .choices { display:grid; position:relative; grid-template-columns:repeat(3,1fr); background:var(--card); padding:4px; border-radius:999px; }
    .choices::before {
      content:''; position:absolute; inset:4px auto 4px 4px; width:calc((100% - 8px)/3); border-radius:999px;
      background:var(--lens); box-shadow:var(--soft-edge); transform:translateX(calc(100% * var(--slot)));
      transition:transform .39s var(--spring);
    }
    .number,.step,.detail { display:none; }
    .short { display:block; }
    button {
      position:relative; display:grid; grid-template-columns:1fr; text-align:center;
      font-size:clamp(13px,3.55vw,16px); min-height:44px;
      letter-spacing:-.02em; border-radius:999px;
    }
    .sample { width:min(100%,440px); align-self:center; margin-top:20px; }
    .description { display:grid; margin:20px 0 0; }
    .description p {
      grid-area:1/1; text-wrap:pretty; font-size:16px; line-height:1.45; color:var(--muted);
      opacity:0; visibility:hidden; transition:opacity .22s ease,visibility .22s;
    }
    .description p.current { opacity:1; visibility:visible; }
    .viewport { width:74%; }
  }
  @media (max-width:359px) {
    button { font-size:12px; }
    .description p { font-size:15px; }
  }
  @media (prefers-reduced-motion:reduce) {
    .choices::before { transition:none; }
  }
</style>
