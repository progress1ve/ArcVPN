import { Check, WarningCircle, Clock, Headphones, ArrowsClockwise, X } from '@phosphor-icons/react'
import { useCabinet } from '../hooks/useCabinet'
import { validBankLink } from '../hooks/usePayment'
import { Button } from './Controls'
import { Sheet } from './Sheet'

export function PaymentResultSheet() {
  const { payment, nav } = useCabinet()
  const { state, order, hide, checking } = payment
  if (!order || !payment.visible) return null
  const success =
    order.kind === 'addon'
      ? 'Пакет уже добавлен к вашей подписке.'
      : order.kind === 'trial'
        ? 'Пробный период активирован. Можно подключить устройство.'
        : 'Подписка обновлена. Ваши устройства сохранят доступ.'
  const states = {
    success: ['Оплата прошла', success, Check],
    awaiting: [
      'Ожидаем оплату',
      'Завершите оплату в приложении банка. Мы проверим статус автоматически.',
      Clock,
    ],
    review: [
      'Платёж на проверке',
      'Деньги получены. Поддержка проверит активацию. Повторно платить не нужно.',
      Headphones,
    ],
    canceled: ['Платёж отменён', 'Банк отменил платёж. Вы можете попробовать ещё раз.', X],
    expired: ['Срок оплаты истёк', 'Создайте новый платёж, когда будете готовы.', Clock],
    missing: [
      'Платёж не найден',
      'Проверьте, что вы вошли в нужный аккаунт. Если деньги списались, напишите в поддержку.',
      WarningCircle,
    ],
  } as const satisfies Record<string, readonly [string, string, typeof Check]>
  const [title, description, Icon] = states[state]
  const close = () => {
    hide()
    if (state === 'success') nav.switchTab('home')
  }
  return (
    <Sheet title={title} close={close} className="result-sheet">
      <div className={'result-icon ' + state}>
        <Icon size={32} />
      </div>
      <p role="status">
        {state === 'awaiting' && payment.processing
          ? 'Банк обрабатывает платёж. Мы проверим активацию автоматически. Повторно платить не нужно.'
          : description}
      </p>
      {state === 'awaiting' && (
        <>
          {payment.unavailable && <p role="alert">Нельзя проверить статус. Повторно оплачивать не нужно.</p>}
          {!payment.processing && !payment.unavailable && validBankLink(order.confirmationUrl) && (
            <Button onClick={payment.reopen}>Открыть оплату снова</Button>
          )}
          <Button variant="secondary" icon={ArrowsClockwise} disabled={checking} onClick={payment.check}>
            {checking ? 'Проверяем…' : 'Я оплатил, проверить'}
          </Button>
        </>
      )}
      {state === 'success' && order.kind !== 'addon' && (
        <Button
          onClick={() => {
            close()
            nav.open('connect')
          }}
        >
          Подключить VPN
        </Button>
      )}
      {(state === 'review' || state === 'missing') && (
        <Button
          onClick={() => {
            hide()
            nav.switchTab('support')
            nav.open('chat')
          }}
        >
          Написать в поддержку
        </Button>
      )}
      {(state === 'canceled' || state === 'expired') && (
        <Button
          onClick={() => {
            hide()
            if (order.kind === 'trial') nav.switchTab('home')
            else if (!nav.page) nav.open(order.kind === 'addon' ? 'addons' : 'tariffs')
          }}
        >
          Попробовать снова
        </Button>
      )}
      <Button variant="secondary" onClick={close}>
        Вернуться в кабинет
      </Button>
    </Sheet>
  )
}
