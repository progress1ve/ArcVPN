import { useEffect, useRef } from 'react'
import type { AnimationItem } from 'lottie-web'
import type { CheckoutMethod } from '../lib/contracts'
import bills from '../../../artwork/bills.tgs?url'
import sbp from '../../../artwork/sbp.tgs?url'
import billsStill from '../assets/pay-bills-still.webp'
import sbpStill from '../assets/pay-sbp-still.webp'
import orbit from '../assets/pay-orbit.webp'
import orbitStill from '../assets/pay-orbit-still.png'
import fold from '../assets/pay-fold.webp'
import foldStill from '../assets/pay-fold-still.png'

import card from '../assets/pay-card.webp'
import cardStill from '../assets/pay-card-still.webp'

const paymentArtwork = {
  card: { motion: card, still: cardStill },
  crypto: { motion: orbit, still: orbitStill },
  cryptobot: { motion: fold, still: foldStill },
}

export function PaymentArtwork({
  method,
  size,
}: {
  method: keyof typeof paymentArtwork
  size: number
}) {
  const { motion, still } = paymentArtwork[method]
  return (
    <picture className="crypto-payment-artwork" data-method={method}>
      <source media="(prefers-reduced-motion: reduce)" srcSet={still} />
      <source type="image/webp" srcSet={motion} />
      <img src={still} width={size} height={size} alt="" />
    </picture>
  )
}


async function readSticker(url: string, signal: AbortSignal) {
  const response = await fetch(url, { signal })
  if (!response.ok || !response.body) throw new Error('Sticker unavailable')
  const stream = response.body.pipeThrough(new DecompressionStream('gzip'))
  return new Response(stream).json()
}

export function PaymentSticker({
  confirmation,
  method = 'sbp',
}: {
  confirmation: boolean
  method?: CheckoutMethod | null
}) {
  if (confirmation && (method === 'card' || method === 'crypto' || method === 'cryptobot')) {
    return (
      <div className="payment-emblem" aria-hidden="true">
        <PaymentArtwork method={method} size={96} />
      </div>
    )
  }
  return <LottiePaymentSticker showSbp={confirmation} />
}

export function SbpMark() {
  return <LottiePaymentSticker showSbp compact />
}

function LottiePaymentSticker({ showSbp, compact }: { showSbp: boolean; compact?: boolean }) {
  const container = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const element = container.current
    if (!element || !('DecompressionStream' in window)) return
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let controller: AbortController | undefined
    let animation: AnimationItem | undefined
    function stop() {
      controller?.abort()
      animation?.destroy()
      animation = undefined
      element?.replaceChildren()
      element?.removeAttribute('data-playing')
    }
    function sync() {
      stop()
      if (motion.matches || !element) return
      controller = new AbortController()
      const { signal } = controller
      void Promise.all([
        import('lottie-web/build/player/lottie_light'),
        readSticker(showSbp ? sbp : bills, signal),
      ])
        .then(([{ default: player }, animationData]) => {
          if (signal.aborted) return
          animation = player.loadAnimation({
            container: element,
            renderer: 'svg',
            loop: true,
            autoplay: true,
            animationData,
          })
          animation.addEventListener('data_failed', () => {
            if (!signal.aborted) stop()
          })
          element.dataset.playing = 'true'
        })
        .catch(() => {
          if (!signal.aborted) stop()
        })
    }
    sync()
    motion.addEventListener?.('change', sync)
    return () => {
      motion.removeEventListener?.('change', sync)
      stop()
    }
  }, [showSbp])
  return (
    <span className={compact ? 'payment-mark sbp-mark' : 'payment-emblem'} aria-hidden="true">
      <span ref={container} className="payment-sticker" />
      <img src={showSbp ? sbpStill : billsStill} width="96" height="96" alt="" />
    </span>
  )
}
