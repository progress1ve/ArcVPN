import { useState } from 'react'
import { tg } from '../../lib/telegram'
import { pendingKey } from '../hooks/usePayment'
import { api } from '../lib/api'
import { saveSession } from '../lib/format'
import { SignOut } from './Icons'
import { Confirm } from './Sheet'

export function Logout({ compact = false }: { compact?: boolean }) {
  const [logout, setLogout] = useState(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  if (tg?.initData) return null
  async function signOut() {
    setWorking(true)
    try {
      await api.logout()
      for (const key of [pendingKey, 'arcvpn-email-flow', 'arcvpn-paid-trial-dismissed'])
        saveSession(key, null)
      location.assign('/app')
    } catch {
      setError('Не удалось выйти. Повторите попытку.')
      setWorking(false)
    }
  }

  return (
    <>
      <button
        type="button"
        className="logout"
        onClick={() => setLogout(true)}
        aria-label="Выйти из аккаунта"
        title="Выйти из аккаунта"
      >
        <SignOut width={20} height={20} /> {!compact && 'Выйти из аккаунта'}
      </button>
      {logout && (
        <Confirm
          close={() => setLogout(false)}
          confirm={signOut}
          busy={working}
          title="Выйти из аккаунта?"
          text="Сеанс в этом браузере завершится. Подписка и подключённые устройства сохранятся."
          action="Выйти"
          danger
          error={error}
        />
      )}
    </>
  )
}
