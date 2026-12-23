<script>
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
  // Distances are relative to the upright handset, so a short viewport
  // gets the same poses with less scrolling. Sticky handles the initial hold.
  $: progress = reducedMotion ? 1 : height ? Math.min(1, scroll / (.97 * height)) : 0
  $: turn = 1 - progress * progress * (3 - 2 * progress)
</script>

<div class="track" class:still={reducedMotion} style:--start={start+'px'} aria-hidden="true">
  <div class="pin">
    <div class="scene" style:--turn={turn} style:--in={progress}>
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
                pathLength="3" stroke-dasharray="2 1" transform="rotate(-90 32 32)" />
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
          <strong>Поддержка</strong>
          <small>В кабинете</small>
        </div>
      </div>
      <div class="objects near">
        <img class="edge" src={rim} alt="" width="669" height="363" />
        <img class="low" src={rim} alt="" width="669" height="363" />
        <img class="far" src={shieldRight} alt="" width="549" height="669" />
      </div>
      <div class="model" class:upright={progress === 1} bind:clientHeight={height}>
        <div class="phone">
          <div class="chassis"><i></i><i></i><i></i></div>
          <picture>
            <img src={handset} alt="" width="1233" height="2553" fetchpriority="high" />
          </picture>
        </div>
      </div>
    </div>
  </div>
</div>

<style>
  .track {
    --device:min(23.6vw,clamp(215px,min(max(18.25vw,250px),29.7svh),362px));
    --height:calc(var(--device) * 1702 / 822);
    --hold:calc(var(--height) * .558);
    --lift:calc(var(--height) * .104);
    margin-top:var(--lift);
    position:relative; pointer-events:none; padding-bottom:calc(var(--height) * .34);
  }
  .track::after { content:''; display:block; height:var(--hold); }
  .pin { position:sticky; top:calc(var(--start) + var(--lift) - var(--height) * .04); }
  .scene {
    position:relative; margin:0 auto; width:calc(var(--device) * 4.12); height:var(--height);
    container-type:inline-size; isolation:isolate;
  }
  .model { height:100%; perspective:calc(var(--height) * 8.8); position:relative; z-index:3; }
  /* Paint the face at twice its layout size before the perspective transform.
     The origin, travel and final width stay in the original scene coordinates. */
  .phone {
    width:calc(var(--device) * 2); position:relative; left:50%;
    transform:translate(-50%,-25%) translateX(calc(2.65% * var(--turn))) rotateZ(calc(-8deg * var(--turn)))
      rotateX(calc(12deg * var(--turn))) rotateY(calc(30deg * var(--turn)))
      scale(calc(.625 - .125 * var(--in)));
  }
  /* When the face is square to the viewer, skip the 3D compositor pass. */
  .model.upright { perspective:none; }
  .upright .phone { width:var(--device); transform:translateX(-50%); }
  .chassis {
    position:absolute; inset:.26% .65% .4%; border-radius:16.5% / 8%;
    background:
      linear-gradient(90deg,#d9e7ff80,#1c2b4833 1%,transparent 1.8%,#0012294d 6.45%,transparent 7.5%),
      linear-gradient(180deg,#324463,#a9c5e0 2%,#e0eeff 3.2%,#465775 6%,#263552 9.95%,#0a111f 10% 10.6%,#253350 10.65%,#415174 27%,#242f4a 48%,#161d2e 72%,#47587b 89%,#141926 89.2% 89.8%,#394760 90%,#91a7cb 97%,#191e2a);
    box-shadow:inset 1px 0 0 #e4ecffcc,inset 4px 0 6px #0006,0 16px 27px #041e421e;
    transform:translateX(calc(-6.9% * var(--turn)));
  }
  .chassis i {
    position:absolute; left:1.25%; top:17%; width:2.35%; height:4%;
    border-radius:60% / 15%; background:linear-gradient(90deg,#091326,#536482 23%,#293755 70%,#060f22 92%);
    box-shadow:0 1px 2px #030715,inset 1px 0 #cdd8f580,0 0 0 1px #0e1731;
  }
  .chassis i+i { top:25%; height:7.6%; }
  .chassis i:last-child { top:35%; }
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
    border-radius:2.9cqw; background:var(--card); color:var(--paper);
    line-height:1.16; letter-spacing:-.03em; white-space:nowrap;
    box-shadow:inset 0 0 0 .075cqw #ffffff1a,0 .56cqw 1.55cqw #06204d14;
    transform:translate(-50%,-50%) scale(var(--in))
      translate(var(--x),var(--y)) rotate(var(--angle)) translateZ(0);
  }
  .note strong { display:block; font-size:1.95cqw; font-weight:580; letter-spacing:-.04em; }
  .note small {
    display:block; margin-top:.32cqw; font-size:1.5cqw; color:var(--muted); font-weight:450;
  }
  .symbol {
    width:4.15cqw; aspect-ratio:1; border-radius:50%; background:var(--accent); color:#fff;
    display:grid; place-items:center; margin-bottom:.78cqw;
  }
  .symbol :global(svg) { width:2.55cqw; height:2.55cqw; }
  .total { --x:28cqw; --y:-13.6cqw; --angle:-6deg; }
  .infinity { position:absolute; width:6.7cqw; top:1.72cqw; right:1.7cqw; color:#719bff; }
  .help { --x:33.8cqw; --y:3.3cqw; --angle:2deg; }
  .help .symbol { background:#29314a; color:#95b5ff; }
  .share {
    --x:-31.5cqw; --y:-8.05cqw; --angle:4deg;
    width:28.5cqw; height:17.65cqw; padding:1.72cqw 1.9cqw; border-radius:2.7cqw;
  }
  .share strong { font-size:2cqw; }
  .count { display:block; margin:.35cqw 0 1.05cqw; font-size:3.1cqw; font-weight:600; letter-spacing:-.055em; }
  .count span { color:var(--muted); font-weight:480; }
  .dial { position:absolute; top:1.7cqw; right:1.8cqw; width:7.3cqw; color:#5485ff; }
  .dial svg { display:block; width:100%; }
  .dial :global(.arc-icon) { position:absolute; inset:0; color:var(--paper); }
  .dial :global(.arc-icon svg) { width:3.65cqw; height:3.65cqw; }
  .paired {
    margin-top:.52cqw; display:flex; align-items:center; gap:.68cqw;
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
      --device:clamp(158px,49vw,260px);
      --hold:calc(var(--height) * .32);
      padding-bottom:calc(var(--height) * .28);
    }
    .scene { width:96vw; }
    .phone {
      transform:translate(-50%,-25%) translateX(calc(1.5% * var(--turn))) rotateZ(calc(-7deg * var(--turn)))
        rotateX(calc(12deg * var(--turn))) rotateY(calc(29deg * var(--turn)))
        scale(calc(.565 - .065 * var(--in)));
    }
    .objects img { --dx:0%; --dy:30%; }
    .left { width:15%; left:0; top:17%; }
    .far { width:16.5%; right:1%; top:38%; }
    .top { width:14%; right:6%; top:6%; }
    .low { width:15%; left:4%; top:47%; }
    .one { top:35%; left:10%; width:4%; --dx:-26%; }
    .two { top:59%; left:7%; width:3%; }
    .three { top:24%; right:9%; width:4%; }
    .four { top:59%; right:7%; width:3%; --dx:0%; }
    .back,.edge,.five,.six,.notes { display:none; }
  }
  @media (max-height:520px) and (orientation:landscape) {
    .track { --hold:0px; }
    .pin { position:relative; top:auto; }
  }
  .still { --hold:0px; --lift:0px; padding-bottom:calc(var(--height) * .21); }
  .still .pin { position:relative; top:auto; }
  .still .objects img { animation:none; }
</style>
