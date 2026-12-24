<script>
  import { onMount } from 'svelte'
  import { paintRail, pose } from './landingHandset.js'
  import { createHandset } from './handsetRenderer.js'
  import ArcIcon from './ArcIcon.svelte'
  import reverse from '../assets/landing/reverse.webp'
  import handset from '../assets/landing/handset.webp'
  import shieldLeft from '../assets/landing/shield-left.webp'
  import shieldRight from '../assets/landing/shield-right.webp'
  import facet from '../assets/landing/facet.webp'
  import rim from '../assets/landing/rim.webp'

  export let scroll = 0
  export let start = 0
  export let reducedMotion = false

  let height = 0
  let travel = 0
  let entry = 0
  let canvas
  let preview
  let screen
  let renderer
  let dpr = window.devicePixelRatio || 1
  let compact = false
  let progress = 0
  let frame
  let lastTime
  let goal = 0

  // Keep the document's native scroll. Dampen individual wheel ticks without
  // queuing tweens or letting the model fall behind a continuous gesture.
  function advance(time) {
    const dt = Math.max(0, time - lastTime)
    lastTime = time
    const delta = goal - progress
    if (Math.abs(delta) < .0008) {
      progress = goal
      frame = null
      return
    }
    const lag = Math.min(.08, Math.abs(delta) * Math.exp(-dt / 24))
    progress = goal - Math.sign(delta) * lag
    frame = requestAnimationFrame(advance)
  }

  function follow(value, instant) {
    goal = value
    if (instant || Math.abs(goal - progress) > .6) {
      cancelAnimationFrame(frame)
      progress = goal
      frame = null
    } else if (!frame && progress !== goal) {
      lastTime = performance.now()
      frame = requestAnimationFrame(advance)
    }
  }

  onMount(() => {
    const query = matchMedia('(max-width:720px)')
    const update = () => {
      compact = query.matches
      dpr = window.devicePixelRatio || 1
    }
    const init = () => {
      if (screen.naturalWidth && !renderer) renderer = createHandset(canvas, screen)
    }
    const lost = event => {
      event.preventDefault()
      renderer = null
    }
    update()
    init()
    screen.addEventListener('load', init)
    window.addEventListener('resize', update)
    canvas.addEventListener('webglcontextlost', lost)
    canvas.addEventListener('webglcontextrestored', init)
    return () => {
      renderer?.dispose()
      screen.removeEventListener('load', init)
      window.removeEventListener('resize', update)
      canvas.removeEventListener('webglcontextlost', lost)
      canvas.removeEventListener('webglcontextrestored', init)
      cancelAnimationFrame(frame)
    }
  })

  $: target = reducedMotion ? 1 : height ? Math.min(1, scroll / (.97 * height)) : 0
  $: follow(target, reducedMotion || !height)
  $: angle = pose(progress, compact)
  // Round the two corners of the native sticky path, in CSS pixels.
  function bend(offset, radius) {
    return radius ? Math.max(0, radius - Math.abs(offset)) ** 2 / (4 * radius) : 0
  }
  $: correction = reducedMotion ? 0
    : bend(scroll - travel, height * .21) - bend(scroll - entry, Math.min(entry, height * .1))
  $: if (height && renderer) renderer.draw(angle, progress, height, dpr)
  $: if (height && preview && !renderer) paintRail(preview, angle, progress, height, dpr)
</script>

<div class="track" class:still={reducedMotion} style:--start={start+'px'} aria-hidden="true">
  <div class="pin">
    <div class="scene" style:--in={progress} style:--ease-out={-correction+'px'}>
      <div class="objects">
        <img class="left" src={shieldLeft} alt="" width="592" height="669" />
        <img class="back" src={reverse} alt="" width="563" height="669" />
        <img class="top" src={facet} alt="" width="573" height="669" />
        <span class="star one"></span>
        <span class="star two"></span>
        <span class="star three"></span>
        <span class="star four"></span>
        <span class="star five"></span>
        <span class="star six"></span>
      </div>
      <div class="notes">
        <div class="note share">
          <strong>Устройства</strong>
          <span class="count">2 <span>из 3</span></span>
          <div class="dial">
            <svg viewBox="0 0 64 64" fill="none" stroke-width="6">
              <circle cx="32" cy="32" r="28" stroke="#34353d" />
              <circle cx="32" cy="32" r="28" stroke="currentColor" stroke-linecap="round"
                pathLength="3" stroke-dasharray="2 3" stroke-dashoffset={2 * (1 - progress)} transform="rotate(-90 32 32)" />
            </svg>
            <ArcIcon name="devices" />
          </div>
          <div class="paired"><ArcIcon name="phone" /> Телефон</div>
          <div class="paired"><ArcIcon name="monitor" /> Компьютер</div>
        </div>
        <div class="note total">
          <span class="symbol"><ArcIcon name="signal" /></span>
          <svg class="infinity" viewBox="0 0 94 48" fill="none" stroke="currentColor" stroke-width="6">
            <path d="M47 24 C37 12 31 5 22 5 A19 19 0 0 0 22 43 C31 43 37 36 47 24 S63 5 72 5 A19 19 0 0 1 72 43 C63 43 57 36 47 24Z"/>
          </svg>
          <strong>Безлимит</strong>
          <small>Основной трафик</small>
        </div>
        <div class="note help">
          <span class="symbol"><ArcIcon name="headset" weight="fill" /></span>
          <svg class="voice" viewBox="0 0 90 40" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round">
            <path d="M3 19v2m8-6v10m8-16v22m8-18v14m8-22v30m8-24v18m8-15v12m8-19v26m8-21v16m8-12v8m8-5v2"/>
          </svg>
          <strong>Поддержка</strong>
          <small>В кабинете</small>
        </div>
      </div>
      <div class="objects near">
        <img class="edge" src={rim} alt="" width="669" height="363" />
        <img class="low" src={rim} alt="" width="669" height="363" />
        <img class="far" src={shieldRight} alt="" width="549" height="669" />
      </div>
      <div class="model" class:rendered={!!renderer} class:upright={progress === 1} bind:clientHeight={height}>
        <canvas class="handset" bind:this={canvas}></canvas>
        {#if !renderer}<canvas class="preview" bind:this={preview}></canvas>{/if}
        <div class="phone" style:--pose={angle.transform}>
          <picture>
            <img bind:this={screen} src={handset} alt="" width="1233" height="2553" fetchpriority="high" />
          </picture>
        </div>
      </div>
    </div>
  </div>
  <div class="travel" bind:clientHeight={travel}><div bind:clientHeight={entry}></div></div>
</div>

<style>
  .track {
    --device:min(23.6vw,288px);
    --height:calc(var(--device) * 1702 / 822);
    --hold:min(33svh,var(--height) * .64);
    --entry:clamp(var(--height) * .04, 925px - 100svh, var(--height) * .30);
    --lift:calc(var(--height) * .104);
    margin-top:var(--lift);
    position:relative; pointer-events:none; padding-bottom:calc(var(--height) * .25);
  }
  .travel { height:calc(var(--hold) + var(--entry)); margin-top:calc(-1 * var(--entry)); }
  .travel > div { height:var(--entry); }
  .pin { position:sticky; top:calc(var(--start) + var(--lift) - var(--entry)); }
  .scene {
    position:relative; margin:0 auto; width:calc(var(--device) * 4.12); height:var(--height);
    container-type:inline-size; isolation:isolate;
    translate:0 var(--ease-out);
  }
  .model { height:100%; perspective:calc(var(--height) * 8.8); position:relative; z-index:3; }
  canvas {
    position:absolute; top:50%; left:50%; transform:translate(-50%,-50%);
    width:calc(var(--device) * 720 / 411); height:calc(var(--device) * 1196 / 411);
  }
  /* Keep the same compositing layer when the sticky track enters or leaves the viewport. */
  .handset { transform:translate3d(-50%,-50%,0); will-change:transform; }
  .preview { width:calc(var(--device) * 760 / 411); height:auto; }
  .model:not(.rendered) .handset, .rendered .phone { visibility:hidden; }
  .phone {
    width:calc(var(--device) * 2); position:relative; left:50%;
    transform:var(--pose);
  }
  @media (prefers-reduced-motion:no-preference) {
    .model:not(.upright):not(.rendered) .phone { will-change:transform; }
  }
  .model.upright { perspective:none; }
  .upright .phone { width:var(--device); transform:translateX(-50%); }
  picture { display:block; position:relative; }
  picture img { display:block; width:100%; height:auto; }
  .objects { position:absolute; inset:0; z-index:0; transform:translateY(calc(-10.4% * (1 - var(--in)))); }
  .near { z-index:2; }
  .objects img {
    position:absolute; height:auto;
    translate:calc(var(--dx) * var(--in)) calc(var(--dy) * var(--in));
    rotate:calc(var(--angle) + var(--spin) * var(--in));
    /* The WebPs include a 15% transparent margin around the glass. */
    scale:calc(1.3 * (1 - var(--shrink,.12) * var(--in)));
    animation:drift 5s ease-in-out var(--delay,0s) infinite alternate;
  }
  .left {
    width:14%; left:4%; top:8%; --dx:-32%; --dy:61%; --angle:-9deg; --spin:18deg;
  }
  .back {
    width:13.6%; left:25%; top:12%; --dx:-4%; --dy:20%; --angle:64deg; --spin:-22deg;
    --delay:-2s;
  }
  .top {
    width:11.5%; right:16%; top:7%; --dx:63%; --dy:52%; --angle:4deg; --spin:-14deg;
    --delay:-2.3s;
  }
  .edge {
    width:13%; right:23%; top:39%; --dx:-37%; --dy:61%; --angle:-29deg; --spin:-4deg;
  }
  .low {
    width:15%; left:14.5%; top:46%; --dx:22%; --dy:91%; --angle:45deg; --spin:6deg;
    --delay:-3.8s; --shrink:.17;
  }
  @media (min-width:721px) {
    .objects .edge {
      /* Sweep behind the handset and come forward just over the card corner. */
      translate:calc((var(--dx) - 390% * (1 - var(--in))) * var(--in))
                calc((var(--dy) + 50% * (1 - var(--in))) * var(--in));
      animation:none;
    }
    .objects .low {
      /* Take a lower path while crossing the text on the devices card. */
      translate:calc(var(--dx) * var(--in)) calc((var(--dy) + 310% * (1 - var(--in))) * var(--in));
    }
  }
  .far {
    width:13.7%; right:1.5%; top:30%; --dx:20%; --dy:57%; --angle:11deg; --spin:-27deg;
    --delay:-5.5s; --shrink:.26;
  }
  .star {
    position:absolute; display:block;
    transform:translate(calc(var(--dx) * var(--in)),calc(var(--dy) * var(--in))) scale(calc(1 - .18 * var(--in)));
    width:3.1%; aspect-ratio:1;
    background:#dcebff; opacity:.87; mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cpath d='M14 3Q16 -3 18 3Q20 12 29 14Q35 16 29 18Q20 20 18 29Q16 35 14 29Q12 20 3 18Q-3 16 3 14Q12 12 14 3Z'/%3E%3C/svg%3E") center/contain no-repeat;
  }
  .one { top:25%; left:19%; --dx:135%; --dy:-58%; }
  .two { top:53%; left:12%; width:2.5%; --dx:67%; --dy:174%; opacity:.75; }
  .three { top:20%; right:8%; --dx:54%; --dy:108%; }
  .four { top:50%; right:17%; width:2.5%; --dx:-370%; --dy:187%; opacity:.8; }
  .five { top:39%; left:5%; width:1.6%; --dx:300%; --dy:460%; opacity:.62; }
  .six { top:28%; right:12%; width:1.7%; --dx:-500%; --dy:350%; opacity:.62; }

  /* Opaque cards share an origin behind the handset. Their edges emerge
     naturally at different scroll positions as their sizes increase. */
  .notes {
    /* Supersample the small labels on the rotated cards. */
    position:absolute; inset:0 auto auto 0; z-index:1; container-type:inline-size;
    width:200%; height:200%; transform:scale(.5); transform-origin:top left;
  }
  .note {
    position:absolute; top:65%; left:50%; text-align:left;
    box-sizing:border-box; width:18.2cqw; height:12cqw; padding:1.35cqw 1.65cqw;
    border-radius:2.45cqw; color:var(--paper);
    background:
      radial-gradient(ellipse at var(--light) -40%, #6888c73b, transparent 76%),
      linear-gradient(150deg,#21232c, var(--card) 65%, #111116);
    box-shadow:inset 0 .09cqw .06cqw #ffffff42, inset 0 -.09cqw .08cqw #0006,
      0 .14cqw .05cqw #11131c, 0 1.15cqw 2.4cqw -.9cqw #04153655;
    /* Ease into the final perspective without running a second animation clock. */
    --turn:calc(1 - var(--in));
    line-height:1.16; letter-spacing:-.03em; white-space:nowrap;
    transform:translate(-50%,-50%) scale(var(--in))
      translate(var(--x),var(--y)) perspective(94cqw)
      rotateZ(var(--angle)) rotateY(calc(var(--yaw) * (1 + var(--turn) * 2)))
      rotateX(calc(var(--pitch) - var(--turn) * 22deg));
  }
  .note strong { display:block; font-size:1.95cqw; font-weight:580; letter-spacing:-.04em; }
  .note small {
    display:block; margin-top:.32cqw; font-size:1.5cqw; color:var(--muted); font-weight:450;
  }
  .symbol {
    width:4.15cqw; aspect-ratio:1; border-radius:50%; background:linear-gradient(150deg,#628fff,var(--accent) 70%); color:#fff;
    display:grid; place-items:center; margin-bottom:.78cqw;
  }
  .symbol :global(svg) { width:2.55cqw; height:2.55cqw; }
  .total { --x:28cqw; --y:-13.6cqw; --angle:-7deg; --yaw:-17deg; --pitch:10deg; --light:5%; }
  .infinity { position:absolute; width:6.7cqw; top:1.72cqw; right:1.7cqw; color:#719bff; }
  .help { --x:33.8cqw; --y:3.3cqw; --angle:2deg; --yaw:16deg; --pitch:-10deg; --light:78%; }
  .voice { position:absolute; width:6.3cqw; top:2cqw; left:7.25cqw; color:#82aaff; }
  .help .symbol { background:#30416b; color:#bcd3ff; }
  .share {
    --x:-31.5cqw; --y:-8.05cqw; --angle:4deg; --yaw:16deg; --pitch:11deg; --light:24%;
    width:28.5cqw; height:17.65cqw; padding:1.72cqw 1.9cqw; border-radius:2.5cqw;
  }
  .share strong { font-size:2cqw; }
  .count { display:block; margin:.35cqw 0 1.28cqw; font-size:3.1cqw; font-weight:600; letter-spacing:-.055em; }
  .count span { color:var(--muted); font-weight:480; }
  .dial { position:absolute; top:1.7cqw; right:1.8cqw; width:7.3cqw; color:#5485ff; }
  .dial svg { display:block; width:100%; }
  .dial :global(.arc-icon) { position:absolute; inset:0; color:var(--paper); }
  .dial :global(.arc-icon svg) { width:3.65cqw; height:3.65cqw; }
  .paired {
    margin-top:.65cqw; display:flex; align-items:center; gap:.68cqw;
    font-weight:495; color:#d7dbe6; font-size:1.61cqw;
  }
  .paired :global(svg) { width:2.05cqw; height:2.05cqw; color:#87abff; }
  @keyframes drift { from { transform:translateY(-2%) } to { transform:translateY(3%) } }
  @media (prefers-reduced-motion:no-preference) {
    .model { animation:rise .74s cubic-bezier(.16,.76,.26,1); }
  }
  @keyframes rise { from { opacity:.2; transform:translateY(34px); } }

  @media (max-width:720px) {
    .track {
      --device:clamp(166px,min(56vw,32svh),290px);
      --hold:calc(var(--height) * .45);
      --entry:calc(var(--height) * .17);
      padding-bottom:calc(var(--height) * .28);
    }
    .scene { width:96vw; }
    .left { width:16%; left:5%; top:16%; --dx:-34%; --dy:50%; }
    .far { width:17.5%; right:9%; top:36%; --dx:49%; --dy:69%; }
    .top { width:15%; right:12%; top:7%; --dx:65%; --dy:54%; }
    .low { width:17%; left:8.5%; top:46%; --dx:-42%; --dy:152%; }
    .one { top:35%; left:10%; width:4%; --dx:-93%; }
    .two { top:59%; left:12%; width:3%; --dx:-84%; }
    .three { top:24%; right:9%; width:4%; --dx:83%; }
    .four { top:59%; right:9%; width:3%; --dx:74%; }
    .back,.edge,.five,.six,.notes { display:none; }
  }
  @media (max-height:520px) and (orientation:landscape) {
    .track { --hold:0px; }
    .pin { position:relative; top:auto; }
    .scene { translate:none; }
  }
  .still { --entry:0px; --hold:0px; --lift:0px; padding-bottom:calc(var(--height) * .21); }
  .still .pin { position:relative; top:auto; }
  .still .objects img { animation:none; }
</style>
