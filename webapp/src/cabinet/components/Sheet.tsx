import { useId, useLayoutEffect, useRef, type PointerEvent, type ReactNode } from 'react'
import { ArrowLeft, X } from '@phosphor-icons/react'
import { useCabinet } from '../hooks/useCabinet'
import { haptic } from '../../lib/telegram'

type SheetProps = {
  title: string
  close: () => void
  back?: () => void
  busy?: boolean
  children: ReactNode
  className?: string
}

export function Sheet({ title, close, back, busy = false, children, className = '' }: SheetProps) {
  const {
    nav: { setDialogOpen },
  } = useCabinet()
  const ref = useRef<HTMLDialogElement>(null)
  const drag = useRef<{ id: number; top: number; start: number } | null>(null)
  const label = useId()
  const dismiss = () => {
    const node = ref.current
    if (busy || !node || node.inert) return
    if (!node.animate || matchMedia('(prefers-reduced-motion: reduce)').matches) return close()
    node.inert = true
    node.classList.add('is-closing')
    const desktop = matchMedia('(min-width:900px)').matches
    const finish = () => {
      if (ref.current === node) close()
    }
    node
      .animate(
        [
          { transform: getComputedStyle(node).transform },
          { transform: desktop ? 'scale(.96)' : 'translateY(100%)', opacity: desktop ? 0 : 0.55 },
        ],
        { duration: desktop ? 145 : 190, easing: 'cubic-bezier(.45,0,.8,.55)', fill: 'forwards' },
      )
      .finished.then(finish, finish)
  }

  useLayoutEffect(() => {
    const sheet = ref.current
    if (!sheet?.open) return
    sheet.querySelector<HTMLElement>('.sheet-body')?.scrollTo(0, 0)
    sheet.querySelector('h2')?.focus({ preventScroll: true })
  }, [title])

  useLayoutEffect(() => {
    const sheet = ref.current!
    const trigger = document.activeElement
    sheet.showModal()
    setDialogOpen(true)
    return () => {
      sheet.close()
      setDialogOpen(Boolean(document.querySelector('.arc-sheet[open]')))
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true })
    }
  }, [setDialogOpen])

  function start(e: PointerEvent<HTMLElement>) {
    if (
      busy ||
      !e.isPrimary ||
      e.button !== 0 ||
      matchMedia('(min-width:900px)').matches ||
      (e.target as Element).closest('button')
    )
      return
    drag.current = { id: e.pointerId, top: e.clientY, start: e.timeStamp }
    e.currentTarget.setPointerCapture(e.pointerId)
  }

  function move(e: PointerEvent<HTMLElement>) {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    const sheet = ref.current!
    sheet.classList.add('is-dragging')
    sheet.style.setProperty('--shift', Math.max(0, e.clientY - d.top) + 'px')
  }

  function finish(e: PointerEvent<HTMLElement>) {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    drag.current = null
    const sheet = ref.current!
    sheet.classList.remove('is-dragging')
    sheet.style.removeProperty('--shift')
    const dy = e.clientY - d.top
    if (e.type === 'pointerup' && (dy > 90 || (dy > 30 && dy / (e.timeStamp - d.start) > 0.6))) {
      haptic('light')
      dismiss()
    }
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={label}
      className={'arc-sheet ' + className}
      onCancel={(e) => {
        e.preventDefault()
        if (!busy && !ref.current?.inert) back ? back() : dismiss()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          const r = e.currentTarget.getBoundingClientRect()
          if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
            dismiss()
        }
      }}
    >
      <header
        className="sheet-head"
        onPointerDown={start}
        onPointerMove={move}
        onPointerUp={finish}
        onPointerCancel={finish}
        onLostPointerCapture={finish}
      >
        <div className="sheet-handle" aria-hidden="true" />
        {back && (
          <button
            className="circle sheet-back"
            aria-label="Выбрать другой способ"
            onClick={back}
            disabled={busy}
          >
            <ArrowLeft size={21} />
          </button>
        )}
        <h2 id={label} tabIndex={-1}>
          {title}
        </h2>
        <button className="circle" aria-label="Закрыть" onClick={dismiss} disabled={busy}>
          <X size={21} />
        </button>
      </header>
      <div className="sheet-body">{children}</div>
    </dialog>
  )
}

export function Confirm({
  title,
  text,
  action,
  confirm,
  busy,
  close,
  danger = false,
  error,
}: {
  title: string
  text: string
  action: string
  confirm: () => void
  busy: boolean
  close: () => void
  danger?: boolean
  error?: string
}) {
  return (
    <Sheet title={title} busy={busy} close={close} className="confirm-sheet">
      <p>{text}</p>
      {error && <p role="alert">{error}</p>}
      <button className={'arc-btn ' + (danger ? 'danger' : 'primary')} onClick={confirm} disabled={busy}>
        {busy ? 'Подождите…' : action}
      </button>
      <button className="arc-btn secondary" onClick={close} disabled={busy}>
        Отмена
      </button>
    </Sheet>
  )
}
