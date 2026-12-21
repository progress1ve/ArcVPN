import { useState } from 'react'
import { CaretDown, ChatCircle, Copy } from '../components/Icons'
import { Header, Button } from '../components/Controls'
import { Illustration } from '../components/Illustrations'
import { useCabinet } from '../hooks/useCabinet'

const faqs = [
  [
    'VPN не подключается',
    'Обновите подписку в приложении и попробуйте «Автовыбор». Если это не помогло, напишите в чат, укажите модель устройства и текст ошибки.',
  ],
  [
    'Как подключить новое устройство?',
    'Нажмите «Подключить VPN» на главной, выберите устройство, установите Happ или INCY и импортируйте подписку. Каждое устройство занимает одно место.',
  ],
  [
    'Не открывается сайт или приложение',
    'Попробуйте профиль с обходом глушилок и перезапустите приложение. Если сервис всё ещё недоступен, напишите нам его название.',
  ],
  [
    'Как управлять автопродлением?',
    'Откройте «Профиль», затем «Автопродление». Там можно проверить способ оплаты и отключить следующие списания.',
  ],
]

export function SupportScreen() {
  const { nav, session, copy } = useCabinet()
  const id = session.account?.telegram_id ?? session.status?.telegram_id
  const [selected, setSelected] = useState(-1)
  return (
    <section className="arc-support">
      <Header back={false}>Поддержка</Header>
      <div className="support-intro">
        <Illustration name="support" />
        <h2>Мы рядом</h2>
        <p>Напишите нам, если что-то не получается. История диалога сохранится здесь.</p>
        <Button icon={ChatCircle} onClick={() => nav.open('chat')}>
          Перейти в чат
        </Button>
      </div>
      <h2>Частые вопросы</h2>
      <div className="arc-group faq">
        {faqs.map(([question, answer], i) => (
          <article key={question}>
            <button
              aria-expanded={selected === i}
              aria-controls={'faq-' + i}
              onClick={() => setSelected(selected === i ? -1 : i)}
            >
              {question}
              <CaretDown width={19} height={19} />
            </button>
            <div className="faq-panel" aria-hidden={selected !== i} id={'faq-' + i}>
              <div>
                <p>{answer}</p>
              </div>
            </div>
          </article>
        ))}
      </div>
      {id != null && (
        <Button variant="quiet" icon={Copy} onClick={() => copy(String(id), 'ID скопирован')}>
          Скопировать ID для поддержки
        </Button>
      )}
    </section>
  )
}
