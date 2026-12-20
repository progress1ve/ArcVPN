// Sized WebP derivatives of the five original transparent renders in public/assets/arc-flow.
import gift from '../assets/referral-gift-v2.webp'
import phone from '../assets/referral-gift-phone-v4.webp'
import support from '../assets/support-agent-v2.webp'
import happ from '../assets/connect-happ-phone-v2.webp'
import incy from '../assets/connect-incy-phone-v1.webp'

const art = { gift, phone, support, happ, incy }

export function Illustration({ name }: { name: keyof typeof art }) {
  return (
    <div className={'arc-art art-' + name} aria-hidden="true">
      <img alt="" src={art[name]} draggable={false} decoding="async" />
    </div>
  )
}
