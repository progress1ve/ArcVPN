import { createRoot } from 'react-dom/client'
import { Component, type ReactNode } from 'react'
import { getTelegramPhoto } from './lib/avatar'
import { Cabinet } from './Cabinet'
import './styles/base.css'
import './styles/navigation.css'
import './styles/account.css'
import './styles/access.css'
import './styles/purchase.css'
import './styles/community.css'
import './styles/motion.css'

class Boundary extends Component<{ children: ReactNode }> {
  state = { error: false }
  static getDerivedStateFromError() {
    return { error: true }
  }
  render() {
    return this.state.error ? (
      <button className="cabinet-retry" onClick={() => location.reload()}>
        Не удалось открыть кабинет. Повторить
      </button>
    ) : (
      this.props.children
    )
  }
}

export function mountCabinet(element: HTMLElement) {
  const photo = getTelegramPhoto()
  if (photo) {
    const avatar = new Image()
    avatar.referrerPolicy = 'no-referrer'
    avatar.src = photo
  }
  const root = createRoot(element)
  root.render(
    <Boundary>
      <Cabinet />
    </Boundary>,
  )
  return root
}
