# Вызов менеджера и документация клиентов — 2026-11-25

Запрос владельца и скриншот задают расположение. В открытом чате одна кнопка «Позвать менеджера» сразу под последним ответом ИИ. Пока запрос выполняется, кнопка отключена. После принятия под ответом остаётся статус «Менеджер приглашён». При сбое показать сообщение рядом с кнопкой и сохранить возможность повтора. Ввод и черновик остаются доступны. На месте приглашения используется и текущий статус переданного диалога. Для закрытого диалога или если уже ответил менеджер, кнопка скрыта.

POST /api/support/manager принимает целое message_id последнего ответа ИИ в активном обращении текущего пользователя. Транзакция сохраняет передачу, подавляет зависшую генерацию и повторную отправку заявки. Если ИИ уже пометил обращение как требующее менеджера, явный вызов остаётся доступен. По первому принятому запросу используется текущая адресация уведомлений поддержки. Исправить геоданные автоматически кнопка не пытается.

Поиск по коротким проверенным выдержкам официальных руководств Happ и INCY добавляет подходящие материалы к текущему запросу. Произвольные адреса из чата не запрашиваются. Для geosite.dat объяснить несоответствие правила и файла и дать один подтверждённый шаг для известного клиента. XrayCore без текста ошибки запрашивает точную ошибку. Источник проверить по клиенту и показать ссылку. Смена провайдера OpenCode зависит от доступного ключа Console и теста. Не менять подключение или конфигурацию узлов.

Проверка: авторизация, чужой/устаревший ответ, повтор, поздняя генерация, закрытый чат, уже переданное обращение, интерфейс на 360/768/1280/1600, сборка клиента и совместимость старых ассетов, публичный API. Проверки отправки ведутся на тестовых данных без уведомлений реальных менеджеров. Откат — revert, восстановление прежней сборки и перезапуск API. Состояние уже переданных обращений сохраняется.

## Проверка перед публикацией

101 тест поддержки прошёл на отдельной базе. Проверены подмена идентификатора, закрытый чат, повторный вызов, подавление позднего ответа ИИ и уведомление только при первом принятом запросе. Проверка в браузере на 360, 768, 1280 и 1600 px показала кнопку высотой 44 px сразу под ответом ИИ, без горизонтальной прокрутки. После нажатия отображается статус, черновик остаётся в поле. За исходное состояние взят скриншот владельца. Vite собрал клиент, предыдущие ассеты сохранены. Существующие предупреждения legacy CSS.

[Happ: маршрутизация](https://www.happ.su/main/dev-docs/routing) · [INCY: маршрутизация](https://docs.incy.cc/routing/) · [INCY: импорт](https://docs.incy.cc/deep-links/) · [OpenCode Console](https://opencode.ai/docs/console/api/inference/)

## Публикация

Runtime `b8486ea7` опубликован в main и применён fast-forward на Poland. Перезапущен только API подписки. API и бот активны, health 200, новый и предыдущий клиентские ассеты доступны, запрос к приглашению без авторизации возвращает 401. Синтетический запрос к реальному Groq распознал индикатор загрузки геофайлов Happ и вернул ссылку на инструкцию. Ответы по ошибке geosite.dat для обоих клиентов проверены с продакшен-кодом. Кнопка и черновик проверены в браузере на тестовой переписке. Реальным менеджерам тестовые уведомления не отправлялись.

OpenCode Console остаётся доступным адаптером. Активный провайдер Groq. В приложении поиск по проверенным выдержкам работает независимо от провайдера. Следующий шаг для смены модели — действующий ключ Console и сравнение ответов на тех же сценариях. Поиск по произвольным сайтам в приложении не используется.

## CDN edge retirement — 2026-11-29

Owner approved production delivery of the tested DNS route. Best Bypass and AutoSelect LTE reserve reuse cdn-de.arccnet.space and the existing 24000/10 XHTTP route in group ee-origin (Royale 89.248.65.242). Keep Host/SNI, URLs and traffic multiplier 1. Remove the pinned entry from choices and probes. Verify generated LTE and standard subscriptions, admin labels and a persisted LatencyLab batch. Rollback is a scoped Git revert, which would restore the failed pinned entry.

Local acceptance: 14 focused checks passed, admin type check passed. Vite built with esnext and minification disabled after Windows denied esbuild temporary file deletion.

Production runtime c9a0552d fast-forwarded on Poland. Subscription service and operator timer active. Verified rendered LTE and standard profiles against production data. Public admin serves the new DNS label. LatencyLab 2026-11-29 13:59 MSK passed all five Orel mobile networks. The preceding run lacked a Beeline response and passed the other four.

## LTE alerts for sustained incidents
A confirmed ongoing outage now yields a daily reminder on a new UTC day with a failed check. Reminder events from one batch are combined by CDN path. Existing thresholds for first alert and recovery remain. Eight alert and LatencyLab tests passed. Rollback: revert this commit.

Owner clarification: one successful tunnel check silently rearms alerts. Three failures trigger a fresh incident. Reminders continue only while failures persist.

## Friend access in the main users directory
Show currently active friend access as a searchable row with name, expiry, LTE traffic and a link to the existing management page. Guest credentials stay in the management endpoint. Acceptance: API returns one row per active guest, Cyrillic search works, expired/revoked guests stay out of the main list. Local suites: 15 passed; admin type check and build passed. Rollback: revert this commit.

## Subscription operations in admin profile
Use the existing subscriptions.manage endpoint to edit a subscription term, apply a tariff or manual base LTE and device limits, and reset LTE usage with panel identity verification. Preserve subscription credentials and purchased quota bonuses. TypeScript and Vite build passed. API, profile and LTE tests passed. Rollback by reverting the release.
