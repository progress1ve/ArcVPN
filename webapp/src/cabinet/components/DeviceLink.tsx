import { Copy, Devices, TelevisionSimple } from './Icons'
import { platforms } from '../lib/platforms'
import { useCabinet } from '../hooks/useCabinet'
import { Button } from './Controls'

export function Platform({ name, size = 23 }: { name: string; size?: number }) {
  if (name === 'incy')
    return (
      <span className="incy-mark" aria-hidden="true">
        INCY
      </span>
    )
  const key = name === 'ios' || name === 'macos' || name === 'iphone' ? 'apple' : name
  if (key === 'tv') return <TelevisionSimple width={size} height={size} />
  if (!Object.prototype.hasOwnProperty.call(platforms, key)) return <Devices width={size} height={size} />
  const path = platforms[key as keyof typeof platforms]
  return (
    <svg viewBox={path.vb} width={size} height={size} fill="currentColor" aria-hidden="true">
      <path d={path.d} />
    </svg>
  )
}

export function DeviceLink() {
  const {
    session: { access },
    copy,
  } = useCabinet()
  const url = access.link?.sub_url
  if (!url) return null
  return (
    <Button variant="secondary" icon={Copy} onClick={() => copy(url, 'Ссылка подписки скопирована')}>
      Скопировать ссылку подписки
    </Button>
  )
}
