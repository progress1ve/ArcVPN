<script>
  import home from '../assets/orbit/home.webp'
  import connect from '../assets/orbit/connect.webp'
  import devices from '../assets/orbit/devices.webp'

  const screens = [
    { title: 'Подписка', image: home, alt: 'Главная кабинета со сроком подписки и остатком трафика',
      copy: 'Смотрите, сколько дней осталось и сколько устройств подключено. Здесь же можно продлить подписку.' },
    { title: 'Подключение', image: connect, alt: 'Выбор платформы для установки приложения',
      copy: 'Выберите устройство, установите Happ или INCY по инструкции и импортируйте ссылку. В приложении включите «Автовыбор» или выберите страну.' },
    { title: 'Устройства', image: devices, alt: 'Список подключённых устройств с управлением свободными местами',
      copy: 'Переименуйте устройства, чтобы отличать их друг от друга. При смене телефона освободите место для нового.' },
  ]
  let current = location.hash === '#steps' ? 1 : 0
  let start
  function swipe(event) {
    if (!start) return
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
  <h2 id="apps-title">Всё под рукой<br />в личном кабинете</h2>
  <div class="choices" id="steps" role="group" aria-label="Экраны кабинета">
    {#each screens as screen, i}
      <button aria-pressed={i===current} aria-controls="sample" on:click={() => current=i}>
        <span>{screen.title}</span>
        <span class="explanation">{screen.copy}</span>
      </button>
    {/each}
  </div>
  <div class="display" id="sample" aria-live="polite">
    <div class="phone" on:touchstart|passive={event => start=event.touches[0]} on:touchend={swipe}>
      <div class="viewport">
        {#each screens as screen,i}
          <img class:current={current===i} src={screen.image} alt={screen.alt} aria-hidden={current!==i}
            loading="lazy" decoding="async" width="660" height="1428" />
        {/each}
      </div>
    </div>
    <p class="caption">Пример кабинета</p>
  </div>
  <div class="mobile-copy" aria-live="polite">
    {#each screens as screen,i}
      <p class:current={current===i} aria-hidden={current!==i}>{screen.copy}</p>
    {/each}
  </div>
</section>

<style>
  section {
    display:grid;
    grid-template-columns: 1fr 1.07fr;
    column-gap:7%;
    align-items:center;
    padding-block:var(--space);
    border-top:1px solid var(--rule);
  }
  h2 { grid-column:2; align-self:end; margin-bottom:48px; }
  .choices { grid-column:2; align-self:start; }
  button {
    display:block; width:100%; text-align:left; position:relative;
    border-left:2px solid #252b38; padding:4px 6px 6px 26px; color:var(--muted);
    transition:color .18s, border-color .25s;
  }
  button+button { margin-top:26px }
  button[aria-pressed=true] { border-color:var(--accent); color:white; }
  button span:first-child { font-size:clamp(20px,1.56vw,24px); font-weight:550; letter-spacing:-.04em; }
  .explanation { display:block; margin-top:7px; color:var(--muted); line-height:1.55; max-width:415px; text-wrap:pretty; font-size:16px; }
  .display {
    grid-area:1/1/3/2; position:relative; isolation:isolate; display:grid;
    place-items:center; padding-top:12px;
  }
  .display::before {
    content:''; position:absolute; inset:-4% -18%; z-index:-1;
    background:radial-gradient(ellipse at 48% 47%,#22375b 0%,#101d36 35%,transparent 69%);
  }
  .phone {
    width:clamp(248px,21vw,305px); border-radius:17% / 8.13%; position:relative;
    background:linear-gradient(120deg,#a4acbf,#393f4c 9%,#80899b 26%,#272b31 40%,#101216 80%,#505a6d);
    padding:3px; box-shadow:0 22px 45px #0008, 0 2px 6px #000b, inset 0 0 1px 1px #bbc2d2;
    touch-action:pan-y pinch-zoom;
  }
  .viewport { position:relative; aspect-ratio:660/1428; border:6px solid #020306; border-radius:16% / 7.6%; overflow:hidden; background:#06070a; }
  .viewport::after { content:''; position:absolute; inset:1.4% 35% auto; height:3.75%; border-radius:40px; background:#010205; }
  img { position:absolute; inset:0; width:100%; height:100%; opacity:0; transform:translateX(6%); transition:opacity .2s,transform .32s cubic-bezier(.2,.8,.25,1); }
  img.current { opacity:1; transform:none; }
  .caption { margin-top:22px; color:var(--muted); font-size:13px; }
  .mobile-copy { display:none; }
  @media (hover:hover) { button:hover { color:white; } }
  @media(max-width:980px) {
    section { column-gap:4%; grid-template-columns:.87fr 1.13fr; }
    h2 { margin-bottom:32px; }
    button { padding-left:20px; }
    button+button { margin-top:20px; }
    .explanation { font-size:15px; }
  }
  @media(max-width:720px) {
    section { display:flex; flex-direction:column; align-items:stretch; }
    h2 { align-self:auto; margin-bottom:26px; }
    .choices { display:flex; align-self:auto; gap:0; justify-content:space-between; }
    button { width:auto; border-left:0; border-bottom:2px solid transparent; padding:12px 0; }
    button+button { margin-top:0; }
    button span:first-child { font-size:clamp(13px,3.8vw,17px); letter-spacing:-.03em; }
    .explanation { display:none; }
    .mobile-copy { display:grid; order:2; color:var(--muted); line-height:1.52; font-size:15px; margin:17px 0 8px; }
    .mobile-copy p { grid-area:1/1; visibility:hidden; }
    .mobile-copy p.current { visibility:visible; }
    .display { order:3; }
    .display::before { inset:0; }
    .phone { width:min(64vw,245px); }
  }
  @media(prefers-reduced-motion:reduce) { button,img { transition:none; } }
</style>
