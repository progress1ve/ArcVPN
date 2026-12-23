<script>
  import ArcIcon from './ArcIcon.svelte'
  import agent from '../cabinet/assets/support-agent-v2.webp'
  import reverse from '../assets/landing/reverse.webp'
  import handset from '../assets/landing/handset.webp'
  import shieldLeft from '../assets/landing/shield-left.webp'
  import shieldRight from '../assets/landing/shield-right.webp'
  import facet from '../assets/landing/facet.webp'
  import rim from '../assets/landing/rim.webp'

  export let progress = 0
  export let reducedMotion = false

  const clamp = value => Math.max(0, Math.min(1, value))
  $: straight = reducedMotion ? 1 : progress * (2 - progress)
  $: details = reducedMotion ? 1 : clamp((progress - .12) / .66)
</script>

<div class="scene" aria-hidden="true" style:--turn={1-straight} style:--in={details}>
  <div class="objects">
    <img class="left" src={shieldLeft} alt="" width="456" height="515" />
    <img class="top" src={facet} alt="" width="441" height="515" />
    <img class="far" src={shieldRight} alt="" width="423" height="515" />
    <img class="low" src={rim} alt="" width="515" height="279" />
    <img class="back" src={reverse} alt="" width="404" height="515" />
    <img class="edge" src={rim} alt="" width="515" height="279" />
    <span class="star one"></span>
    <span class="star two"></span>
    <span class="star three"></span>
    <span class="star four"></span>
  </div>
  <div class="model">
    <div class="phone">
      <div class="chassis"><i></i><i></i><i></i></div>
      <picture>
        <img src={handset} alt="" width="822" height="1702" fetchpriority="high" />
      </picture>
    </div>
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
</div>

<style>
  .scene {
    width:min(1136px,max(64vw,880px)); margin:0 auto; position:relative;
    isolation:isolate; pointer-events:none; padding:0 0 clamp(90px,9vw,146px);
  }
  .model { perspective:1490px; position:relative; z-index:2; }
  .phone {
    width:min(30%,64vh / 2.07); min-width:245px; position:relative; margin:auto;
    transform:rotateZ(calc(-8deg * var(--turn))) rotateY(calc(24deg * var(--turn))) rotateX(calc(14deg * var(--turn)));
    transform-origin:50% 27%;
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
  .objects { position:absolute; inset:0; }
  @media (min-width:721px) {
    .objects img { translate:calc(var(--slide,0) * var(--in) * 1%) 0; }
    .objects .far { --slide:8; }
    .objects .left { --slide:-11; }
    .objects .low { --slide:-9; }
  }
  .objects img {
    position:absolute; height:auto; filter:drop-shadow(0 10px 24px #072f9420);
    animation:drift 6.8s ease-in-out var(--delay,0s) infinite alternate;
  }
  .left { width:14%; left:3%; top:8%; rotate:-8deg; }
  .top { width:10%; right:16%; top:6%; --delay:-2.3s; }
  .far { width:14%; right:1.5%; top:26%; rotate:10deg; --delay:-5.5s; }
  .low { width:15%; left:16%; top:36%; z-index:1; --delay:-3.8s; rotate:45deg; }
  .back { width:13%; left:26%; top:12%; rotate:64deg; --delay:-2s; }
  .edge { width:12%; right:23%; top:30%; rotate:-24deg; --delay:-3.2s; scale:1 .62; }
  .star {
    position:absolute; display:block; width:3.1%; aspect-ratio:1;
    background:#dcebff; opacity:.87; mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cpath d='M14 3Q16 -3 18 3Q20 12 29 14Q35 16 29 18Q20 20 18 29Q16 35 14 29Q12 20 3 18Q-3 16 3 14Q12 12 14 3Z'/%3E%3C/svg%3E") center/contain no-repeat;
  }
  .one { top:18%; left:20%; }
  .two { top:39%; left:10%; width:2.2%; opacity:.75; }
  .three { top:15%; right:8%; }
  .four { top:38%; right:19%; width:2.2%; opacity:.74; }
  .note {
    display:flex; text-align:left; gap:14px; align-items:center;
    padding:17px 19px; position:absolute; z-index:1; border-radius:21px;
    background:linear-gradient(150deg,#1d2434,#10141e); color:var(--paper);
    font-size:clamp(16px,1.3vw,20px); font-weight:520; letter-spacing:-.025em;
    box-shadow:inset 0 1px 0 #ffffff28,0 12px 32px #12356632;
    opacity:var(--in); transform:translateX(calc(var(--offset) * (1 - var(--in)))) rotate(var(--angle));
  }
  .note strong { display:block; font-weight:590; }
  .note small,.share div { display:flex; align-items:center; gap:7px; color:#b6c1d9; font-size:.78em; font-weight:440; }
  .share { right:68%; top:21%; --angle:5deg; --offset:75%; display:block; padding:20px; }
  .share div { margin-top:5px; }
  .share .meter { margin-top:17px; gap:4px; }
  .meter i { flex:1; height:5px; background:#4381ff; border-radius:8px; }
  .meter i:last-child { background:#394155; }
  .total { left:68%; top:15%; --angle:-6deg; --offset:-70%; }
  .help { left:71%; top:43%; --angle:4deg; --offset:-86%; padding:13px 22px 13px 11px; gap:10px; }
  .help img { object-fit:contain; height:auto; }
  @keyframes drift { from { transform:translateY(-3%) rotate(-3deg) } to { transform:translateY(4%) rotate(5deg) } }
  @media (prefers-reduced-motion:no-preference) {
    .scene { animation:rise .74s cubic-bezier(.16,.76,.26,1); }
  }
  @keyframes rise { from { opacity:.2; transform:translateY(34px); } }
  @media (max-width:960px) {
    .scene { width:96vw; }
    .note { gap:9px; padding:14px; font-size:15px; border-radius:17px; }
    .phone { width:30vw; min-width:0; }
  }
  @media (max-width:720px) {
    .scene { padding-bottom:84px; }
    .phone { width:clamp(158px,49vw,260px); }
    .left { width:16%; left:0; top:14%; }
    .far { width:17%; right:1%; top:33%; }
    .top { width:14%; right:6%; top:6%; }
    .low { width:17%; left:6%; top:37%; }
    .one { top:30%; left:12%; width:5%; }
    .two { top:52%; left:7%; width:3%; }
    .three { top:24%; right:9%; width:4%; }
    .four { top:56%; right:7%; width:3%; }
    .back,.edge,.note { display:none; }
  }
  @media (prefers-reduced-motion:reduce) {
    .objects img { animation:none; }
  }
</style>
