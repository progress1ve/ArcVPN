<script>
  import { onMount } from 'svelte'
  import { paintRail, pose } from './landingHandset.js'
  import { createHandset } from './handsetRenderer.js'
  import ArcIcon from './ArcIcon.svelte'
  import handset from '../assets/landing/handset.webp'
  import arc from '../assets/landing/haze-arc.webp'
  import bolt from '../assets/landing/haze-bolt.webp'
  import pulse from '../assets/landing/haze-pulse.webp'
  import mark from '../assets/landing/haze-mark.webp'
  import infinity from '../assets/landing/haze-infinity.webp'
  import shield from '../assets/landing/haze-shield.webp'

  export let scroll = 0
  export let start = 0
  export let skyHeight = 0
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

  // Critical damping keeps the pose and the cards on a single, reversible timeline.
  // Solve the spring analytically so the timing is independent of the refresh rate.
  let velocity = 0
  function advance(time) {
    const dt = Math.max(0, Math.min(50, time - lastTime)) / 1000
    lastTime = time
    const rate = 24
    const decay = Math.exp(-rate * dt)
    const offset = progress - goal
    const slope = velocity + rate * offset
    const remaining = (offset + slope * dt) * decay
    velocity = (velocity - rate * slope * dt) * decay
    if (Math.abs(remaining) < .0005 || remaining * offset <= 0) {
      progress = goal
      velocity = 0
      frame = null
      return
    }
    progress = goal + remaining
    frame = requestAnimationFrame(advance)
  }

  function follow(value, instant) {
    goal = value
    if (instant) {
      cancelAnimationFrame(frame)
      progress = goal
      velocity = 0
      frame = null
      return
    }
    if ((goal - progress) * velocity < 0) velocity = 0
    if (frame == null && progress !== goal) {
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

  $: range = .97 * height
  $: target = reducedMotion ? 1 : range ? Math.min(1, scroll / range) : 0
  $: follow(target, reducedMotion || !height)
  $: angle = pose(progress, compact)
  // Round the two corners of the native sticky path, in CSS pixels.
  function bend(offset, radius) {
    return radius ? Math.max(0, radius - Math.abs(offset)) ** 2 / (4 * radius) : 0
  }
  // Smooth the entry and exit of the sticky scene without hijacking document scroll.
  function displacement(y, start, end) {
    return Math.min(y, start) + Math.max(0, y - end)
  }
  $: position = progress * range
  // Match the dark band in the lower fifth of the sky. The sticky track only
  // travels through the background between entry and release.
  $: pinned = position - displacement(position, entry, travel)
  $: dusk = skyHeight * .81 - start - pinned
  $: lag = displacement(Math.min(scroll, range), entry, travel) - displacement(position, entry, travel)
  $: correction = reducedMotion ? 0
    : bend(position - travel, height * .21) - bend(position - entry, Math.min(entry, height * .1))
      - 96 * Math.tanh(lag / 96)
  $: if (height && renderer) renderer.draw(angle, progress, height, dpr)
  $: if (height && preview && !renderer) paintRail(preview, angle, progress, height, dpr)
</script>

<div class="track" class:still={reducedMotion} style:--start={start+'px'} aria-hidden="true">
  <div class="pin">
    <div class="scene" style:--in={progress} style:--dusk={dusk+'px'} style:--ease-out={-correction+'px'}>
      <div class="objects">
        <div class="medal left">
          <img src={arc} alt="" width="640" height="640" />
          <span class="reflection"></span>
        </div>
        <div class="medal back">
          <img src={pulse} alt="" width="640" height="640" />
          <span class="reflection"></span>
        </div>
        <div class="medal top">
          <img src={mark} alt="" width="640" height="640" />
          <span class="reflection"></span>
        </div>
        <div class="medal far">
          <img src={shield} alt="" width="640" height="640" />
          <span class="reflection"></span>
        </div>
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
        <div class="medal edge">
          <img src={infinity} alt="" width="640" height="640" />
          <span class="reflection"></span>
        </div>
        <div class="medal low">
          <img src={bolt} alt="" width="640" height="640" />
          <span class="reflection"></span>
        </div>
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
  .near { z-index:2; --shade-opacity:34%; }
  .medal {
    --shift-y:calc((var(--dy) + var(--arc,0%) * (1 - var(--in))) * var(--in));
    position:absolute; top:calc(var(--level) * 100%); aspect-ratio:1; container-type:inline-size;
    translate:calc(-50% + var(--dx) * var(--in)) calc(-50% + var(--shift-y));
    rotate:calc(var(--spin) * var(--in));
    scale:calc(1 - var(--shrink,.12) * var(--in));
    animation:drift 5s ease-in-out var(--delay,0s) infinite alternate;
  }
  /* Light catches the raised metal, not the transparent corners of the render.
     The base shadow is static. Only the reflection moves inside its mask. */
  .medal img {
    display:block; width:100%; height:auto;
    filter:drop-shadow(1cqw 4.8cqw 5.2cqw rgb(1 11 47 / var(--shade-opacity,29%)));
  }
  .back { --shade-opacity:21%; }
  @supports (mask-image:linear-gradient(white,black)) or (-webkit-mask-image:linear-gradient(white,black)) {
    .reflection {
      position:absolute; inset:0; overflow:hidden;
      background:linear-gradient(150deg,#d9eaff36,transparent 39% 61%,#00113632);
      -webkit-mask:var(--finish) center / contain no-repeat;
      mask:var(--finish) center / contain no-repeat;
    }
    /* Reflect the lower sky only on metal. The same vertical coordinates drive
       the path and the reflection, so the bottom medals pick up darkness first. */
    .reflection::after {
      content:''; position:absolute; inset:0;
      --center:calc(var(--level) * var(--height) + var(--shift-y) + var(--lift) * var(--in));
      transform:translateY(clamp(0%,var(--dusk) - var(--center),100%));
      background:linear-gradient(transparent 25%, #01092122 58%, #02081d40 85%, #03081b4c);
    }
    .reflection::before {
      content:''; position:absolute; inset:-30% 0;
      background:linear-gradient(90deg, transparent 9%, #10234a30 24%, transparent 32%,
        #d2e6ff22 38%, #e8f4ff70 46%, #f6fbffb0 50%, #eff8ff62 54%,
        #bedaff20 64%, transparent 80%);
      transform:rotate(var(--tilt)) translateX(calc(var(--from) + var(--sweep) * var(--in)));
    }
  }
  .left { --finish:url('../assets/landing/specular-arc.webp'); --from:-19%; --sweep:43%; --tilt:26deg; }
  .back { --finish:url('../assets/landing/specular-pulse.webp'); --from:18%; --sweep:-43%; --tilt:-23deg; }
  .top { --finish:url('../assets/landing/specular-mark.webp'); --from:-10%; --sweep:42%; --tilt:-31deg; }
  .far { --finish:url('../assets/landing/specular-shield.webp'); --from:28%; --sweep:-50%; --tilt:-32deg; }
  .edge { --finish:url('../assets/landing/specular-infinity.webp'); --from:20%; --sweep:-54%; --tilt:21deg; }
  .low { --finish:url('../assets/landing/specular-bolt.webp'); --from:-22%; --sweep:55%; --tilt:35deg; }
  @media (prefers-reduced-motion:no-preference) {
    .reflection::before { animation:catch-light 5s ease-in-out var(--delay,0s) infinite alternate; }
  }
  @keyframes catch-light { from { translate:-5% 0; } to { translate:5% 0; } }
  /* Centre each pre-tilted medal on the same axis as its scroll path. */
  .left { width:16.7%; left:8.5%; --level:0.26; --dx:-26%; --dy:115%; --spin:12deg; --shrink:0; }
  .back { width:17.2%; left:35%; --level:0.36; --dx:-3%; --dy:-5%; --spin:-12deg; --delay:-2s; }
  .top { width:17.7%; left:76%; --level:0.24; --dx:65%; --dy:10%; --spin:-14deg; --delay:-2.3s; --shrink:.23; }
  .edge { width:15.5%; left:67%; --level:0.46; --dx:-14%; --dy:38%; --spin:-8deg; }
  .low { width:17.8%; left:23%; --level:0.55; --dx:10%; --dy:77%; --spin:6deg; --delay:-3.8s; }
  .far { width:17.8%; left:91%; --level:0.54; --dx:17%; --dy:34%; --spin:-20deg; --delay:-5.5s; --shrink:.24; }
  @media (min-width:721px) {
    /* Follow the right rail and descend below the emerging traffic label. */
    .objects .edge { --arc:60%; }
    .total { translate:0 calc(-18cqw * (1 - var(--in))); }
    .objects .low { --arc:205%; }
  }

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

  @media (min-width:721px) and (max-width:1100px) {
    .left { --dx:0%; }
    .far { --dx:7%; }
  }
  @media (max-width:720px) {
    .track {
      --device:clamp(180px,min(65vw,36svh),334px);
      --hold:calc(var(--height) * .45);
      --entry:calc(var(--height) * .17);
      padding-bottom:calc(var(--height) * .28);
    }
    .scene { width:96vw; }
    /* Keep vertical clearance on short screens as the three medals fan out. */
    .left { width:min(25%,var(--height) * .207); left:13%; --level:0.08; --dx:-14%; --dy:134%; }
    .back { width:min(21%,var(--height) * .174); left:11.5%; --level:0.45; --dx:-10%; --dy:71%; }
    .top { width:min(25%,var(--height) * .207); left:87%; --level:0.15; --dx:14%; --dy:54%; }
    .low { width:min(28%,var(--height) * .232); left:15%; --level:0.76; --dx:-12%; --dy:28%; }
    .edge { width:min(26%,var(--height) * .216); left:87%; --level:0.59; --dx:8%; --dy:-19%; }
    .far { width:min(26%,var(--height) * .216); left:86%; --level:0.83; --dx:13%; --dy:28%; }
    .notes { display:none; }
  }
  @media (max-height:520px) and (orientation:landscape) {
    .track { --hold:0px; }
    .pin { position:relative; top:auto; }
    .scene { translate:none; }
  }
  .still { --entry:0px; --hold:0px; --lift:0px; padding-bottom:calc(var(--height) * .21); }
  .still .pin { position:relative; top:auto; }
  .still .medal, .still .reflection::before { animation:none; }
</style>
