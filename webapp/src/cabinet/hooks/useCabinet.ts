import { createContext, useContext } from 'react'
import type { Navigation } from './useNavigation'
import type { Session } from './useSession'
import type { usePayment } from './usePayment'

interface CabinetValue {
  session: Session
  nav: Navigation
  payment: ReturnType<typeof usePayment>
  toast: (text: string) => void
  copy: (value: string, label: string) => Promise<void>
}

export const CabinetContext = createContext<CabinetValue | null>(null)

export function useCabinet() {
  const value = useContext(CabinetContext)
  if (!value) throw new Error('CabinetProvider is missing')
  return value
}
