# Компоненты и состояния

[Карта](../../DESIGN.md) · [Токены](arcvpn-style.md) · [Движение](media.md)

## Как собрать экран кабинета

[Cabinet.tsx](../../webapp/src/cabinet/Cabinet.tsx) создаёт main, задаёт .arc-page, класс текущего экрана и режим inner. Проверьте аналог в [SettingsScreen](../../webapp/src/cabinet/screens/SettingsScreen.tsx) и [useNavigation](../../webapp/src/cabinet/hooks/useNavigation.ts). Контент возвращайте из раздела screens. Не создавайте ещё один main, корневой отступ и копию панели вкладок. Имена маршрутов и кнопки возврата остаются в текущей системе навигации.

Рабочая заготовка для вложенного экрана в screens с существующими [Controls](../../webapp/src/cabinet/components/Controls.tsx). Пример показывает композицию и переданные обработчики. Данные и права определяет вызывающий код.

```tsx
import { Button, Header, Problem, Row } from '../components/Controls'
import { Bell } from '../components/Icons'

type Props = {
  busy: boolean
  error?: string
  openNotifications: () => void
  save: () => void
}

export function Preferences({ busy, error, openNotifications, save }: Props) {
  return (
    <section>
      <Header>Настройки</Header>
      <div className="arc-actions" aria-busy={busy}>
        <div className="arc-group">
          <Row icon={Bell} title="Уведомления" detail="Сообщения в Telegram"
               disabled={busy} onClick={openNotifications} />
        </div>
        {error && <Problem>{error}</Problem>}
        <Button disabled={busy} onClick={save}>
          {busy ? 'Сохраняем…' : 'Сохранить'}
        </Button>
      </div>
    </section>
  )
}
```

Если новое действие отличается только подписью, иконкой или обработчиком, передайте их через props. Если нужна новая композиция, сначала соедините имеющиеся элементы. Вводите отдельный компонент для самостоятельного поведения, например управления фокусом или общего выбора нескольких значений. Изолируйте стили внутри поверхности и проверьте длинные строки до добавления новой переменной.

## Выбор элемента

| Задача | Реализация и проверяемые размеры |
| --- | --- |
| Заголовок с возвратом | Header, минимум 44px, поля по 46px, снизу 24px. Вложенное пояснение 13px. |
| Главное действие | Button, по умолчанию primary. Ширина 100%, минимум 58px, радиус 999px, padding 13px 15px, gap 9px. На главной высота отдельно задана в [account.css](../../webapp/src/cabinet/styles/account.css). |
| Ещё одно действие | variant="secondary" для графита. quiet для малозаметного действия от 44px, danger для разрушительного действия с фоном #30191B и текстом --bad. |
| Информационный блок | .arc-card с padding 20px. .arc-pair для пары метрик. .arc-group объединяет Row единым фоном, разделитель 1px только между соседями. |
| Строка | Row с onClick становится кнопкой со стрелкой 18px. Без обработчика остаётся статичной. min-height 62px, padding 14px 16px, gap 12px. Для правой части предусмотрен end. Исключить вложенные кнопки. |
| Поле | input или textarea внутри .arc, min-height 52px, padding 14px 16px, радиус 16px, текст 16px. Связать label и поле. Описание ошибки связать через aria-describedby. Образец — [LoginScreen](../../webapp/src/cabinet/screens/LoginScreen.tsx). |
| Переключатель | Строка с role="switch", aria-checked и .arc-switch. Трек 48 × 29px, поля 3px, круг 23px, смещение 19px. Кликабельна вся строка. |
| Варианты / количество | Segments принимает options, label, value, change. Равные колонки, padding 4px, кнопка от 43px, выбранное значение через aria-pressed. Число меняется через Stepper. |
| Диалог | [Sheet и Confirm](../../webapp/src/cabinet/components/Sheet.tsx) отвечают за dialog, заголовок, возврат, закрытие и busy. Не дублировать скролл подложки. Пример — [PaymentMethodSheet](../../webapp/src/cabinet/components/PaymentMethodSheet.tsx). |
| Краткий результат | toast в Cabinet живёт 2600ms. Ширина до min(440px,85vw), padding 12px 19px, радиус 24px. Светлая плашка с тёмным текстом без перехвата нажатий. Для исправимой ошибки нужен постоянный Problem. |

В [способах оплаты](../../webapp/src/cabinet/styles/purchase.css) между вариантами 9px, строка от 78px, радиус 20px, фон --raised, active и focus-visible используют #22242A. Сохранять сумму, название тарифа и доступные способы в исходном порядке. Стикеры не заменяют подпись. [Устройства](../../webapp/src/cabinet/screens/DevicesScreen.tsx) сохраняют свою структуру строк и действий.

## Состояния кабинета

| Состояние | Ожидаемое поведение |
| --- | --- |
| hover | При hover:hover и pointer:fine у доступной основной кнопки brightness(.96), у вторичной и .circle 1.13, у ряда вариантов 1.12. Не делать hover единственным способом открыть действие. |
| active | Для доступной кнопки scale(.975) на 90ms. При reduced motion без сжатия. |
| focus-visible | Контур 2px --fg с отступом 3px. У вкладок смещён внутрь на 2px, чтобы не обрезался. |
| disabled | Атрибут disabled блокирует повтор. Базовая opacity .48, .arc-btn .45. Не отключать весь экран из-за одной строки. |
| loading | Первый вход — .arc-center и aria-busy. При локальной операции сохранять контекст, занятое действие и текст состояния. Для сообщения загрузки использовать role="status". |
| error | Problem даёт role="alert", поддерживает retry. Сохранить черновик, не показывать успех до подтверждения. |
| empty | Объяснить отсутствие данных. При активном фильтре дать возможность сбросить его. Не выдавать сетевую ошибку за пустую выборку. |

## Панель управления

Используйте [SectionHeading](../../admin_webapp/src/components/admin/SectionHeading.tsx), [AdminSearch](../../admin_webapp/src/arcvpn/AdminSearch.tsx) и локальные правила [workspace.css](../../admin_webapp/src/styles/workspace.css). Для нового списка начните с [AdminPayments](../../admin_webapp/src/pages/AdminPayments.tsx).

- Сначала итог, затем поиск, период, способ и статус, ниже результаты и пагинация. Сохранять состояние фильтра при возврате из карточки. В списке платежей отдельно показать покупателя, заказ, тариф, [способ](../../admin_webapp/src/arcvpn/MethodMark.tsx), сумму и статус. Для manual_review пояснение внутри details, выборка «Не выдано» и счётчик остаются доступны. В тикетах виден автор последнего сообщения.
- .ops-primary от 48px, padding 12px 21px, радиус 999px, disabled .55. Обновление от 44px, иконка 20px. У .ops-segment padding 4px, gap 3px, радиус 24px, перенос вариантов. Кнопки от 40px, текст 14px/550. В тёмной теме выбранная кнопка использует переменные навигации.
- Для простого фильтра оставить именованный select, как у периода в реестре. Для сложного выбора и меню действий проверить [Select](../../admin_webapp/src/components/primitives/Select/Select.tsx) и [DropdownMenu](../../admin_webapp/src/components/primitives/DropdownMenu/DropdownMenu.tsx). Проверить Esc, стрелки, Enter, фокус после закрытия и обрезку у края экрана. На сайте «Ещё» поддерживает и pointerenter, и кнопку с aria-expanded.
- В таблицах th 13px, td 14px, вертикальные поля 14px. Сравнимые числа выровнять по одному краю. В [WeekSummary](../../admin_webapp/src/arcvpn/WeekSummary.tsx) высота столбца в px равна `3 + 40 * day.count / max`. Ноль отмечен data-empty. Сохранить подписи дней, количество оплат, период, МСК и валюту. Не использовать один цвет как единственный носитель значения.
