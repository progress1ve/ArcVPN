<script>
  import ArcIcon from './ArcIcon.svelte'
  import agent from '../cabinet/assets/support-agent-v2.webp'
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
  $: progress = reducedMotion || !height ? 1 : Math.min(1, scroll / (.97 * height))
  $: turn = 1 - progress * progress * (3 - 2 * progress)
</script>

<div class="track" class:still={reducedMotion} style:--start={start+'px'} aria-hidden="true">
  <div class="pin">
    <div class="scene" style:--turn={turn} style:--in={progress}>
      <div class="objects">
        <img class="left" src={shieldLeft} alt="" width="592" height="669" />
        <img class="back" src={reverse} alt="" width="563" height="669" />
        <img class="top" src={facet} alt="" width="573" height="669" />
        <img class="edge" src={rim} alt="" width="669" height="363" />
        <span class="star one"></span>
        <span class="star two"></span>
        <span class="star three"></span>
        <span class="star four"></span>
        <span class="star five"></span>
        <span class="star six"></span>
      </div>
      <div class="note share">
        <strong>2 из 3 устройств</strong>
        <div><ArcIcon name="devices" size={20} /> Телефон и компьютер</div>
        <div class="meter"><i></i><i></i><i></i></div>
      </div>
      <div class="note total">
        <ArcIcon name="signal" size={26} />
        <div><small>Основной трафик</small><strong>Безлимит</strong></div>
      </div>
      <div class="note help">
        <img src={agent} width="52" height="52" alt="" />
        <div><strong>Поддержка</strong><small>В кабинете</small></div>
      </div>
      <div class="objects near">
        <img class="low" src={rim} alt="" width="669" height="363" />
        <img class="far" src={shieldRight} alt="" width="549" height="669" />
      </div>
      <div class="model" bind:clientHeight={height}>
        <div class="phone">
          <div class="chassis"><i></i><i></i><i></i></div>
          <picture>
            <img src={handset} alt="" width="822" height="1702" fetchpriority="high" />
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
  .phone {
    width:var(--device); position:relative; margin:auto;
    transform:translateX(calc(5.3% * var(--turn))) rotateZ(calc(-8deg * var(--turn)))
      rotateX(calc(12deg * var(--turn))) rotateY(calc(30deg * var(--turn)))
      scale(calc(1.25 - .25 * var(--in)));
  }
  .chassis {
    position:absolute; inset:.5% 1.1% .6%; border-radius:17.2% / 8.5%;
    background:linear-gradient(180deg,#324463,#c6d9fc 3%,#36435b 7%,#1e2d4d 9%,#5f739c 29%,#303957 64%,#131c30 93%,#91a7cb 97%,#191e2a);
    box-shadow:inset 1px 0 0 #e4ecffcc,inset 4px 0 6px #0006,0 16px 27px #041e421e;
    transform:translateX(calc(-6.4% * var(--turn)));
  }
  .chassis i {
    position:absolute; left:1.55%; top:17%; width:2.2%; height:4%;
    border-radius:60% / 15%; background:linear-gradient(90deg,#0d1930,#4c597a 50%,#14233b);
    box-shadow:0 1px 2px #030715,inset .5px 0 #cdd8f580;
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
    width:13%; right:23%; top:39%; --dx:-27%; --dy:45%; --angle:-29deg; --spin:-4deg;
    transform:scaleY(.39); animation-name:none;
  }
  .low {
    width:15%; left:14.5%; top:46%; --dx:22%; --dy:91%; --angle:45deg; --spin:6deg;
    --delay:-3.8s; --shrink:.17;
  }
  @media (min-width:721px) {
    .objects .low {
      /* Take a lower path while crossing the text on the devices card. */
      translate:calc(var(--dx) * var(--in)) calc((var(--dy) + 217% * (1 - var(--in))) * var(--in));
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
  .note {
    position:absolute; z-index:1; top:65%; left:50%; text-align:left;
    display:flex; align-items:center; gap:1.15cqw; padding:1.6cqw;
    border-radius:2.1cqw; background:linear-gradient(145deg,#22293a,#0d1019);
    color:var(--paper); font-size:2cqw; font-weight:520; letter-spacing:-.025em;
    box-shadow:inset 0 1px 0 #ffffff28,0 1.3cqw 2.8cqw #12356632;
    transform:translate(-50%,-50%) scale(var(--in))
      translate(var(--x),var(--y)) rotate(var(--angle));
  }
  .note strong { display:block; font-weight:600; }
  .note small,.share div {
    display:flex; align-items:center; gap:.7cqw; color:#b6c1d9; font-size:1.58cqw; font-weight:440;
  }
  .share {
    --x:-31.8cqw; --y:-9cqw; --angle:4deg;
    width:28.5cqw; display:block; padding:2.3cqw 2.1cqw 3.65cqw;
  }
  .share strong { font-size:2.65cqw; }
  .share div { margin-top:.4cqw; }
  .share :global(svg) { width:2.1cqw; height:2.1cqw; }
  .share .meter { margin-top:1.5cqw; gap:.4cqw; }
  .meter i { flex:1; height:.68cqw; background:#4381ff; border-radius:8px; }
  .meter i:last-child { background:#394155; }
  .total { --x:27.8cqw; --y:-13.2cqw; --angle:-6deg; padding:2.1cqw 1.7cqw; }
  .total :global(svg) { width:2.7cqw; height:2.7cqw; }
  .help {
    --x:30.95cqw; --y:4.15cqw; --angle:3deg;
    padding:1.8cqw 4.1cqw 1.8cqw 1.1cqw; gap:.75cqw;
  }
  .help img { object-fit:contain; height:auto; width:4.9cqw; }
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
      transform:translateX(calc(3% * var(--turn))) rotateZ(calc(-7deg * var(--turn)))
        rotateX(calc(12deg * var(--turn))) rotateY(calc(29deg * var(--turn)))
        scale(calc(1.13 - .13 * var(--in)));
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
    .back,.edge,.five,.six,.note { display:none; }
  }
  @media (max-height:520px) and (orientation:landscape) {
    .track { --hold:0px; }
    .pin { position:relative; top:auto; }
  }
  .still { --hold:0px; --lift:0px; padding-bottom:calc(var(--height) * .21); }
  .still .pin { position:relative; top:auto; }
  .still .objects img { animation:none; }
</style>
