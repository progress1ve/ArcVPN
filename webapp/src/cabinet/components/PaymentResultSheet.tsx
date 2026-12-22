import { Check, WarningCircle, Clock, Headset, ArrowsClockwise, X } from './Icons'
import { useCabinet } from '../hooks/useCabinet'
import { validBankLink } from '../hooks/usePayment'
import { Button } from './Controls'
import { Sheet } from './Sheet'

export function PaymentResultSheet() {
  const { payment, nav, session } = useCabinet()
  const { state, order, hide, checking } = payment
  if (!order || !payment.visible) return null
  const success =
    order.kind === 'addon'
      ? 'Пакет уже добавлен к вашей подписке.'
      : order.kind === 'trial'
        ? 'Пробный период активирован. Можно подключить устройство.'
        : 'Подписка обновлена. Ваши устройства сохранят доступ.'
  const isCrypto = order.method === 'crypto' || order.method === 'cryptobot'
  const awaitingText =
    order.method === 'cryptobot'
      ? 'Завершите оплату в CryptoBot. Мы проверим статус автоматически.'
      : order.method === 'crypto'
        ? 'Завершите оплату криптовалютой. Мы проверим статус автоматически.'
        : order.method === 'card'
          ? 'Завершите оплату на странице банка. Мы проверим статус автоматически.'
          : 'Завершите оплату в приложении банка. Мы проверим статус автоматически.'
  const canceledText = isCrypto
    ? 'Платёж был отменён. Вы можете попробовать ещё раз.'
    : 'Банк отменил платёж. Вы можете попробовать ещё раз.'
  const processingText = isCrypto
    ? 'Платёж обрабатывается. Мы проверим активацию автоматически. Повторно платить не нужно.'
    : 'Банк обрабатывает платёж. Мы проверим активацию автоматически. Повторно платить не нужно.'
  const states = {
    success: ['Оплата прошла', success, Check],
    awaiting: ['Ожидаем оплату', awaitingText, Clock],
    review: [
      'Платёж на проверке',
      'Деньги получены. Поддержка проверит активацию. Повторно платить не нужно.',
      Headset,
    ],
    canceled: ['Платёж отменён', canceledText, X],
    expired: ['Срок оплаты истёк', 'Создайте новый платёж, когда будете готовы.', Clock],
    missing: [
      'Платёж не найден',
      'Проверьте, что вы вошли в нужный аккаунт. Если деньги списались, напишите в поддержку.',
      WarningCircle,
    ],
  } as const satisfies Record<string, readonly [string, string, typeof Check]>
  const [title, description, Icon] = states[state]
  const active = session.access.active
  const support = session.status?.links?.support_url
  const close = () => {
    hide()
    if (state === 'success') nav.switchTab('home')
  }
  return (
    <Sheet title={title} close={close} className="result-sheet">
      <div className={'result-icon ' + state}>
        <Icon width={32} height={32} />
      </div>
      <p role="status">
        {state === 'success' && !active
          ? 'Оплата получена. Проверяем активацию подписки.'
          : state === 'awaiting' && payment.processing
            ? processingText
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
      {state === 'success' && active && order.kind !== 'addon' && (
        <Button
          onClick={() => {
            close()
            nav.open('connect')
          }}
        >
          Подключить VPN
        </Button>
      )}
      {(state === 'review' || state === 'missing') && !active && support?.startsWith('https://') && (
        <a className="arc-btn primary" href={support} target="_blank" rel="noopener">
          Помощь с оплатой
        </a>
      )}
      {(state === 'review' || state === 'missing') && active && (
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
        {active ? 'Вернуться в кабинет' : 'Закрыть окно'}
      </Button>
    </Sheet>
  )
}
