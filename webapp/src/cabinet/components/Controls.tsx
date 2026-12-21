import type { ButtonHTMLAttributes, ReactNode, CSSProperties } from 'react'
import { ArrowLeft, CaretRight, Minus, Plus, type Icon } from './Icons'
import { selectionHaptic, tg } from '../../lib/telegram'
import { useCabinet } from '../hooks/useCabinet'

export function Brand() {
  return (
    <div className="arc-brand">
      <img width="25" height="23" src={import.meta.env.BASE_URL + 'assets/arc-flow/arc-logo.svg'} alt="" />
      <span>ArcVPN</span>
    </div>
  )
}

export function Metric({ value }: { value: string }) {
  const match = /^(\d[\d.,\u00a0\u202f]*)(\s.+)$/.exec(value)
  if (!match) return <>{value}</>
  return (
    <>
      {match[1]}
      <span className="arc-unit">{match[2]}</span>
    </>
  )
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'danger' | 'quiet'
  icon?: Icon
}
export function Button({ variant = 'primary', icon: Icon, className = '', children, ...props }: ButtonProps) {
  return (
    <button type="button" className={'arc-btn ' + variant + ' ' + className} {...props}>
      {Icon && <Icon width={21} height={21} />}
      {children}
    </button>
  )
}

export function Header({
  children,
  back = true,
  sub,
}: {
  children: ReactNode
  back?: boolean
  sub?: string
}) {
  const { nav } = useCabinet()
  return (
    <header className="arc-header">
      {back && (
        <button
          className={'circle back' + (tg?.initData && tg?.BackButton ? ' native' : '')}
          onClick={nav.back}
          aria-label="Назад"
        >
          <ArrowLeft width={22} height={22} />
        </button>
      )}
      <div>
        <h1 tabIndex={-1}>{children}</h1>
        {sub && <p>{sub}</p>}
      </div>
    </header>
  )
}

export function Row({
  icon: Icon,
  title,
  detail,
  end,
  onClick,
  danger,
  disabled,
}: {
  icon: Icon
  title: string
  detail?: ReactNode
  end?: ReactNode
  onClick?: () => void
  danger?: boolean
  disabled?: boolean
}) {
  const contents = (
    <>
      <span className="row-icon">
        <Icon width={22} height={22} />
      </span>
      <span className="row-label">
        <strong>{title}</strong>
        {detail != null && <small>{detail}</small>}
      </span>
      {end ?? (onClick && <CaretRight className="row-arrow" width={18} height={18} />)}
    </>
  )
  const className = 'arc-row' + (danger ? ' destructive' : '')
  return onClick ? (
    <button className={className} onClick={onClick} disabled={disabled}>
      {contents}
    </button>
  ) : (
    <div className={className}>{contents}</div>
  )
}

export function Segments<T extends string>({
  options,
  label,
  value,
  change,
}: {
  options: readonly (readonly [T, string])[]
  label: string
  value: T
  change: (key: T) => void
}) {
  const index = Math.max(
    0,
    options.findIndex(([key]) => value === key),
  )
  return (
    <div
      role="group"
      aria-label={label}
      className="arc-segments"
      style={{ '--count': options.length, '--index': index } as CSSProperties}
    >
      {options.map(([key, title]) => (
        <button
          key={key}
          aria-pressed={key === value}
          onClick={() => {
            if (key !== value) {
              selectionHaptic()
              change(key)
            }
          }}
        >
          {title}
        </button>
      ))}
    </div>
  )
}

export function Stepper({
  min,
  max,
  value,
  change,
}: {
  min: number
  max: number
  value: number
  change: (n: number) => void
}) {
  const move = (delta: number) => {
    selectionHaptic()
    change(value + delta)
  }
  return (
    <div className="arc-stepper">
      <button aria-label="Уменьшить количество устройств" disabled={value <= min} onClick={() => move(-1)}>
        <Minus width={19} height={19} />
      </button>
      <output>{value}</output>
      <button aria-label="Увеличить количество устройств" disabled={value >= max} onClick={() => move(1)}>
        <Plus width={19} height={19} />
      </button>
    </div>
  )
}

export function Problem({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return (
    <div className="arc-problem" role="alert">
      {children}
      {retry && <button onClick={retry}>Повторить</button>}
    </div>
  )
}

export function Legal({ payment = false }: { payment?: boolean }) {
  return (
    <p className="arc-legal">
      {payment && 'Оплачивая, вы принимаете '}
      <a target="_blank" rel="noopener" href="/legal/user-agreement">
        {payment ? 'пользовательское соглашение' : 'Пользовательское соглашение'}
      </a>
      {' и '}
      <a target="_blank" rel="noopener" href="/legal/user-agreement#privacy">
        {payment ? 'политику конфиденциальности' : 'политика конфиденциальности'}
      </a>
    </p>
  )
}
