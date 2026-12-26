# Дизайн-система ArcVPN

Визуальный эталон — действующий личный кабинет. Чёрный холст, графитовые поверхности, белый знак. Основной синий `#2E64ED`, градиент кнопки `165deg` от `#326CF3` до `#2357DC`. Эту палитру используют также сайт, админка, [обложки бота и иконки вкладок](docs/design/media.md). Для текста на тёмном фоне и выбранных состояний используйте [оттенки по роли](docs/design/arcvpn-style.md). Важнее всего, чтобы человек сразу видел состояние услуги и понимал следующий шаг.

| Кабинет | Mini App | Шторка оплаты |
| --- | --- | --- |
| ![Главная](docs/design/screens/cabinet.webp) | ![Та же главная с отступами Telegram](docs/design/screens/mini.webp) | ![Выбор способа](docs/design/screens/payment-sheet.webp) |

## С чего начать задачу

1. Определите поверхность, цель пользователя, главное значение и действие. Найдите аналогичный экран по таблице ниже. Сначала откройте его в браузере на нужной ширине, затем прочитайте разметку и применённые стили.
2. Прочитайте [токены и типографику](docs/design/arcvpn-style.md), [компоненты и состояния](docs/design/components.md), [адаптацию интерфейсов](docs/design/interfaces.md) и нужную часть [графики и движения](docs/design/media.md).
3. Используйте существующий компонент и его переменные. При расхождении проверьте итоговый стиль в DevTools с учётом темы, ширины, высоты и родителя. Отклонение, встреченное в одном месте, не становится общим правилом. Обоснуйте новый паттерн до реализации.
4. Сверьте результат с [антипаттернами](docs/design/anti-patterns.md) и [чек-листом](docs/design/checklist.md). Изменение согласованного стандарта сопровождайте обновлением правила, примера и затронутого эталона.

| Задача | Действующий вход и аналог | Визуальный ориентир |
| --- | --- | --- |
| Личный кабинет, React | [Cabinet](webapp/src/cabinet/Cabinet.tsx), [главная](webapp/src/cabinet/screens/HomeScreen.tsx), [список настроек](webapp/src/cabinet/screens/SettingsScreen.tsx) | [Десктоп](docs/design/screens/cabinet-wide.webp), [друзья](docs/design/screens/friends.webp) |
| Telegram Mini App | Тот же кабинет, [инициализация](webapp/src/main.js), [адаптер Telegram](webapp/src/lib/telegram.js) | [Верхняя и нижняя безопасные зоны](docs/design/screens/mini.webp) |
| Админка, React | [ArcAdminRoot](admin_webapp/src/arcvpn/ArcAdminRoot.tsx), [реестр](admin_webapp/src/pages/AdminPayments.tsx) | [Телефон](docs/design/screens/admin-mobile.webp), [десктоп](docs/design/screens/admin.webp) |
| Публичный сайт, Svelte | [LandingPage](webapp/src/views/LandingPage.svelte), [сцена](webapp/src/components/LandingScene.svelte), [инструкция](webapp/src/components/LandingTour.svelte) | [Телефон](docs/design/screens/landing-mobile.webp), [десктоп](docs/design/screens/landing.webp) |
| Telegram-бот | [Старт](bot/handlers/user/start.py), [шаблоны](bot/utils/message_editor.py), [генератор графики](scripts/render_arc_brand.py) | [Девять баннеров](docs/design/screens/bot.webp), [аватар](bot/assets/arc-bot-avatar-v5.png), [Bot Info](bot/assets/arc-welcome-v2.png) |

Снимки интерфейсов показывают композицию на тестовых данных. Для Mini App использована эмуляция Telegram. Коллаж бота собран из девяти PNG в порядке, указанном в [разделе о графике](docs/design/media.md). Цены, даты, имена, статистику и [размеры бонусов](docs/design/interfaces.md#приглашения-в-кабинете-и-боте) берите из соответствующего API.

[Задание на раннюю версию лендинга](docs/design/arcvpn-landing-page-prompt.md) хранит историю. Стили старых экранов Svelte и файлы сборки не задают правила для React-кабинета.
