import { useEffect, useState } from 'react'
import { CaretDown, Pencil, Plus } from '../components/Icons'
import { haptic } from '../../lib/telegram'
import { api } from '../lib/api'
import { useCabinet } from '../hooks/useCabinet'
import type { ApiFailure, Device } from '../lib/contracts'
import { calendar, dateFromServer } from '../lib/format'
import { Button, Header, Problem } from '../components/Controls'
import { Confirm } from '../components/Sheet'
import { DeviceLink, Platform } from '../components/DeviceLink'

const deviceName = (device: Device) =>
  device.display_name ||
  device.model ||
  (device.browser === 'incy'
    ? 'Устройство INCY'
    : device.browser === 'happ'
      ? 'Устройство Happ'
      : 'Устройство')
type Action = { type: 'restore' | 'release'; device: Device }

export function DevicesScreen() {
  const {
    session: { devices, update, access },
    toast,
    nav,
  } = useCabinet()
  const [action, setAction] = useState<Action>()
  const [editing, setEditing] = useState<number>()
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [loading, setLoading] = useState(true)
  const used = devices?.devices.length || 0
  const full = !devices || used >= devices.device_limit

  useEffect(() => {
    let canceled = false
    setLoading(true)
    setError('')
    api
      .devices()
      .then((devices) => {
        if (!canceled) update({ devices })
      })
      .catch(() => {
        if (!canceled) setError('Не удалось обновить список устройств.')
      })
      .finally(() => {
        if (!canceled) setLoading(false)
      })
    return () => {
      canceled = true
    }
  }, [attempt, update])

  async function rename(device: Device) {
    if (!devices || busy || draft.trim().length < 2) return
    setBusy(true)
    setError('')
    try {
      const result = await api.rename(device.id, draft.trim())
      update({
        devices: {
          ...devices,
          devices: devices.devices.map((d) =>
            d.id === device.id ? { ...d, display_name: result.display_name } : d,
          ),
        },
      })
      setEditing(undefined)
      toast('Название изменено')
    } catch {
      setError('Не удалось переименовать устройство.')
    } finally {
      setBusy(false)
    }
  }
  async function confirm() {
    if (!action || busy) return
    setBusy(true)
    setError('')
    try {
      if (action.type === 'release') await api.release(action.device.id)
      else await api.restore(action.device)
      setAction(undefined)
      haptic('success')
      toast(
        action.type === 'release'
          ? 'Место освобождено'
          : 'Доступ восстановлен. Обновите подписку в приложении.',
      )
      setAttempt((n) => n + 1)
    } catch (e) {
      setError(
        (e as ApiFailure).reason === 'device_limit'
          ? 'Все места заняты.'
          : 'Не удалось изменить доступ. Проверьте список устройств.',
      )
    } finally {
      setBusy(false)
    }
  }
  const ask = (type: Action['type'], device: Device) => {
    setEditing(undefined)
    setError('')
    setAction({ type, device })
  }
  const restore = action?.type === 'restore'
  return (
    <section className="arc-settings devices-screen">
      <Header>Устройства</Header>
      {access.link?.sub_url && (
        <>
          <p>Одна ссылка для Happ и INCY на всех устройствах. Старые ссылки продолжают работать.</p>
          <DeviceLink />
        </>
      )}
      {error && !action && <Problem retry={() => setAttempt((n) => n + 1)}>{error}</Problem>}
      {!devices && loading && <p role="status">Обновляем список…</p>}
      {devices && (
        <>
          <h2>
            Подключено {used} из {devices.device_limit}
          </h2>
          {!used && <p>Вы пока не добавили устройства.</p>}
          <div className="arc-group">
            {devices.devices.map((device) => (
              <article className="device-item" key={device.id}>
                <div className="device-title">
                  <span className="row-icon">
                    <Platform name={device.browser === 'incy' ? 'incy' : device.platform} />
                  </span>
                  <span className="row-label">
                    <strong>{deviceName(device)}</strong>
                    <small>
                      {[
                        device.model !== device.display_name && device.model,
                        device.screen_size,
                        device.browser,
                      ]
                        .filter(Boolean)
                        .join(' · ') || 'Нет данных о платформе'}
                    </small>
                  </span>
                </div>
                {editing === device.id ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault()
                      void rename(device)
                    }}
                  >
                    <input
                      aria-label="Название устройства"
                      maxLength={60}
                      minLength={2}
                      autoFocus
                      disabled={busy}
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                    />
                    <div className="device-actions">
                      <button disabled={busy || draft.trim().length < 2}>Сохранить</button>
                      <button type="button" disabled={busy} onClick={() => setEditing(undefined)}>
                        Отмена
                      </button>
                    </div>
                  </form>
                ) : (
                  <div className="device-actions">
                    <button
                      disabled={busy || loading}
                      onClick={() => {
                        setEditing(device.id)
                        setDraft(deviceName(device))
                      }}
                    >
                      <Pencil width={15} height={15} />
                      Название
                    </button>
                    <button
                      className="destructive"
                      disabled={busy || loading}
                      onClick={() => ask('release', device)}
                    >
                      Освободить
                    </button>
                  </div>
                )}
              </article>
            ))}
          </div>
          {Boolean(devices.restorable?.length) && (
            <details className="arc-group">
              <summary>
                Отключённые устройства ({devices.restorable?.length})<CaretDown width={18} height={18} />
              </summary>
              {full && <p>Для восстановления нужно свободное место.</p>}
              {devices.restorable?.map((device) => (
                <article className="device-item" key={device.id}>
                  <div className="device-title">
                    <span className="row-icon">
                      <Platform name={device.platform} />
                    </span>
                    <span className="row-label">
                      <strong>{deviceName(device)}</strong>
                      {device.revoked_at && (
                        <small>Отключено {calendar(dateFromServer(device.revoked_at))}</small>
                      )}
                    </span>
                  </div>
                  <div className="device-actions">
                    <button disabled={busy || full || loading} onClick={() => ask('restore', device)}>
                      Восстановить
                    </button>
                  </div>
                </article>
              ))}
            </details>
          )}
          {access.active && (
            <Button variant="secondary" icon={Plus} onClick={() => nav.open(full ? 'addons' : 'connect')}>
              {full ? 'Докупить места' : 'Подключить устройство'}
            </Button>
          )}
        </>
      )}
      {action && (
        <Confirm
          close={() => {
            setAction(undefined)
            setError('')
            if (error) setAttempt((n) => n + 1)
          }}
          confirm={confirm}
          busy={busy}
          error={error}
          title={restore ? 'Восстановить доступ?' : 'Освободить место?'}
          action={restore ? 'Восстановить' : 'Освободить'}
          danger={!restore}
          text={
            restore
              ? '«' +
                deviceName(action.device) +
                '» снова займёт одно место. Старая ссылка даст доступ к подписке.'
              : '«' +
                deviceName(action.device) +
                '» потеряет доступ к подписке. Освободившееся место можно использовать для другого устройства.'
          }
        />
      )}
    </section>
  )
}
