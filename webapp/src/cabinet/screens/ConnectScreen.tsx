import { useLayoutEffect, useState } from 'react'
import { Illustration } from '../components/Illustrations'
import { CheckCircle, CaretRight, Download, LockKey, Plus } from '../components/Icons'
import { haptic, openExternal, selectionHaptic } from '../../lib/telegram'
import { Header, Button } from '../components/Controls'
import { Platform, DeviceLink } from '../components/DeviceLink'
import { useCabinet } from '../hooks/useCabinet'

const platforms = [
  ['iphone', 'iPhone / iPad', 'App Store (US)'],
  ['android', 'Android', 'APK / Google Play'],
  ['windows', 'Windows', 'Компьютер'],
  ['linux', 'Linux', 'Компьютер'],
] as const
const clients = {
  happ: {
    name: 'Happ',
    iphone: 'https://apps.apple.com/us/app/happ-proxy-utility/id6504287215',
    android: 'https://github.com/Happ-proxy/happ-android/releases/latest/download/Happ.apk',
    windows: 'https://github.com/Happ-proxy/happ-desktop/releases/latest/download/setup-Happ.x64.exe',
    linux: 'https://happ.info/',
  },
  incy: {
    name: 'INCY',
    iphone: 'https://apps.apple.com/us/app/incy/id6756943388',
    android: 'https://play.google.com/store/apps/details?id=llc.itdev.incy',
    windows: 'https://github.com/INCY-DEV/incy-platforms/releases/latest/download/incy-windows-setup.exe',
    linux: 'https://github.com/INCY-DEV/incy-platforms/releases/latest',
  },
}

export function ConnectScreen() {
  const {
    session: { access },
    nav: { localBack, open },
    toast,
  } = useCabinet()
  const [device, setDevice] = useState<(typeof platforms)[number]>()
  const [client, setClient] = useState<keyof typeof clients>('happ')
  const [importing, setImporting] = useState(false)
  const app = clients[client]
  const subKey = access.link

  useLayoutEffect(() => {
    // Keep the native button in sync with the visible step, even on consecutive taps.
    if (!device) return
    localBack.current = () => {
      if (importing) setImporting(false)
      else setDevice(undefined)
    }
    return () => {
      localBack.current = null
    }
  }, [device, importing, localBack])

  function importApp() {
    if (!subKey?.import_url) return
    haptic('medium')
    try {
      // Keep navigation inside the original iOS click for both clients.
      const bridge = new URL(subKey.import_url, location.origin)
      if (client === 'incy') bridge.searchParams.set('client', 'incy')
      openExternal(bridge.href)
    } catch {
      toast('Не удалось открыть приложение. Скопируйте ссылку вручную.')
    }
  }

  return (
    <section className="arc-connect">
      <Header>Подключение</Header>
      {!access.active || !subKey ? (
        <div className="connect-empty">
          <LockKey width={36} height={36} />
          <h2>{access.active ? 'Ссылка пока недоступна' : 'Нет активной подписки'}</h2>
          <p>
            {access.active
              ? 'Напишите в поддержку, чтобы проверить доступ.'
              : 'Оформите подписку, чтобы добавить первое устройство.'}
          </p>
          <Button onClick={() => open(access.active ? 'chat' : 'tariffs')}>
            {access.active ? 'Написать в поддержку' : 'Оформить подписку'}
          </Button>
        </div>
      ) : (
        <>
          <div className="arc-steps" aria-label={'Шаг ' + (!device ? 1 : importing ? 3 : 2) + ' из 3'}>
            <i className="on" />
            <i className={device ? 'on' : ''} />
            <i className={importing ? 'on' : ''} />
          </div>
          {!device ? (
            <>
              <h2>Выберите устройство</h2>
              <p>Для ручного подключения скопируйте общую ссылку. Для автоматического выберите систему.</p>
              <DeviceLink />
              <div className="arc-group">
                {platforms.map((platform) => (
                  <button
                    key={platform[0]}
                    className="arc-row"
                    onClick={() => {
                      selectionHaptic()
                      setDevice(platform)
                    }}
                  >
                    <span className="row-icon">
                      <Platform name={platform[0]} />
                    </span>
                    <span className="row-label">
                      <strong>{platform[1]}</strong>
                      <small>{platform[2]}</small>
                    </span>
                    <CaretRight width={19} height={19} />
                  </button>
                ))}
              </div>
            </>
          ) : !importing ? (
            <>
              <h2>Выберите приложение</h2>
              <p>
                Оба варианта подходят для {device[1]}. Если приложение уже установлено, перейдите к импорту.
              </p>
              <div className="arc-pair app-choice">
                {(['happ', 'incy'] as const).map((key) => (
                  <button
                    key={key}
                    aria-pressed={key === client}
                    onClick={() => {
                      selectionHaptic()
                      setClient(key)
                    }}
                  >
                    <Illustration name={key} />
                    <strong>{clients[key].name}</strong>
                    <small>Поддерживается</small>
                    {key === client && <CheckCircle width={21} height={21} />}
                  </button>
                ))}
              </div>
              <div className="arc-actions">
                <Button icon={Download} onClick={() => openExternal(app[device[0]])}>
                  Установить {app.name}{device[0] === 'android' && client === 'happ' ? ' (APK)' : ''}
                </Button>
                <Button variant="secondary" onClick={() => setImporting(true)}>
                  К импорту подписки
                </Button>
              </div>
            </>
          ) : (
            <>
              <Illustration name={client} />
              <h2>Откройте {app.name}</h2>
              <p>
                Подтвердите добавление подписки в приложении, затем включите VPN. Если переход не сработает,
                вставьте ссылку вручную.
              </p>
              <div className="arc-actions">
                {subKey.import_url && (
                  <Button icon={Plus} onClick={importApp}>
                    Импортировать в {app.name}
                  </Button>
                )}
                <DeviceLink />
              </div>
              <Button variant="quiet" onClick={() => open('chat')}>
                Нужна помощь
              </Button>
            </>
          )}
        </>
      )}
    </section>
  )
}
