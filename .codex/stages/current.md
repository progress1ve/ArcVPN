# Поток 4096 и 24000 · 30 декабря 2026

Выпущено bda87fc5. Локально 107 тестов pytest, проверен staged diff, выполнены push, fast-forward на PL, перезапуск только arcvpn-subscription. На nl-royale проверены nginx -t и reload, контрольная сумма сайта 0f750a51 → 7191e2e27e, резерв /root/arcvpn-20261230-pre-stream.conf. Изолированная проверка обеих конфигураций с 503 и отказом подключения прошла. Relay и нода без перезапуска. Включены все три флага. Отката не было.

Москва до публикации 45/63 → 63/63 полных GET, 5/6 → 6/6 POST, 15/15 MTProto в каждой группе. После публикации 15/15 HTTP на №2–5 и №8, 4/4 через приоритетный Поток 32768 на Автовыборе и Лучшем обходе. LatencyLab Орёл 15/15 новых до выпуска, 14/15 после, повторно 10/10 новых и 10/10 контрольных на 4096. Один отказ Билайна не воспроизвёлся. Проверено 49/49 каталогов, 47 LTE и 2 без LTE, три публичные категории, выбор живого пути монитором. Временные файлы удалены. Следующий шаг — наблюдать Билайн и полноту загрузок вечером. Отчёт и таблицы в docs/research/arcvpn-cdn-fi-20261230.md.

База 20d9fac9. Владелец подтвердил выпуск успешных вариантов. На nl-royale уже есть arcvpn-cdnflush на 127.0.0.1:19368 для 32768. Добавить изолированные nginx-префиксы без смены клиента, ресурсов Яндекс CDN, ee-origin, NL, сертификатов, логики прямых путей или авторизации. На pl-control менять только путь в соответствующих LTE JSON. Ресурс и Host/SNI cdn-de.arccnet.space, TLS 443, XHTTP packet-up, ×1. Для всех строк прежние URL, UUID и квоты. A = /api-lt-flush-4096/ через домен, B = /api-lt-flush-24000/ через 188.72.112.1, C = тот же путь через 188.72.112.2. GET через relay, при ошибке подключения или 503 до заголовков исходный вход, остальные методы напрямую. A → 10012, B и C → 10013.

| Профиль | Пути | Резерв и откат |
|---|---|---|
| Автовыбор | A, B | приоритет 32768 и прежний порядок, отключить соответствующий флаг |
| Лучший обход | A, B | как Автовыбор |
| №2 | A, B | прямой выбор → A → B, откат по флагу |
| №5 | A, B | как №2 |
| №8 | A, B | как №2 |
| №3 | B | прежний адрес и резерв nginx, откат B |
| №4 | C | прежний адрес и резерв nginx, откат C |
| Остальные, одиночные ссылки, без LTE | прежние | изменений нет |

Перед выпуском проверить nginx, реальную передачу Xray из Москвы с контролем размеров, обычные и новые варианты в LatencyLab Орёл по одним операторам и сравнение каталогов. Не считать пропуск измерением. При новых воспроизводимых отказах или недостатке положительных данных оставить соответствующий путь прежним. Выключать выдачу до удаления серверных маршрутов, сохранить совместимость с кэшем. Результаты и историю записать в docs/research.

# Общий выпуск FI и выбор выхода для сервисов · 30 декабря 2026

Выпущено 7815a944. 85 локальных тестов pytest прошли, staged diff проверен, выполнены push, fast-forward на PL и restart только arcvpn-subscription. Перед включением выдачи таймер прочитал обратно 49 из 49 назначений, сохранены исходные идентификаторы, группы, сроки и лимиты. Остальные 415 записей панели без FI. После включения повторная проверка успешна. Контейнер fi-turtle без перезапусков.

Сравнение генератора до и после по всем 49 ключам прошло. 46 подписок по 17 профилей, у владельца 16, две без LTE по 8. Правила добавлены в 11 профилей с прямым путём или 8 без LTE. Чистые CDN совпали целиком. В ссылках добавилась только FI, при сравнении исключён текущий счётчик download. Публичная выдача совпала с расчётной для владельца, участника пилота, обычной подписки и варианта без LTE, в том числе после цикла синхронизации.

Из Москвы через Xray на выпущенной подписке пройдены все 22 из 22 запросов с проверкой тега выхода и ответа Gemini 200 или YouTube 204. На подготовительной копии два запроса стартовали до готовности локального SOCKS, успешны после ожидания сокета. При имитации отказа одной страны в каждом из четырёх смешанных профилей из Москвы прошли 8/8 запросов, включая резерв CDN и сохранение второго прямого сервиса. С PL резерв выбрал CDN, четыре таймаута, повторены таймауты и на старом варианте Автовыбора и №2. Временные файлы удалены. Отката не было. Следующий шаг — проверить с телефона INCY на мобильной сети вход в Gemini и просмотр YouTube. Контент аккаунта, реклама и реальная фильтрация оператором этим тестом не проверены.

База 6395a1b4. Подтверждено владельцем перед изменениями. Сейчас в пилоте 7 ключей, в синхронизации 49, из них 2 без LTE. Цель на pl-control — расширить существующую группу fi-turtle для действующих основных ключей и после проверки разрешений включить выдачу. Не менять серверные входы, LTE, квоты, идентификаторы, ссылки и действующие настройки CDN. Выходы FI и NL — fi.arccnet.space и nl.arccnet.space с теми же SNI, Reality TCP 443 без HTTP, ×1. Для всех строк URL и UUID прежние. В JSON домены Gemini идут через FI, YouTube через NL. Остальные домены сохраняют маршрут. В прямом режиме при отсутствии нужного выхода сервис не переключается на вторую страну.

| Профиль | Прямой вход | Основной выбор | CDN и резерв |
|---|---|---|---|
| Финляндия | FI, NL для YouTube | FI | нет |
| Нидерланды | NL, FI для Gemini | NL | нет |
| Швеция | NL, FI для Gemini | прежний | нет |
| Германия | NL, FI для Gemini | прежний | нет |
| Эстония | NL, FI для Gemini | прежний | нет |
| Польша | NL, FI для Gemini | прежний | нет |
| Ютуб без рекламы | NL, FI для Gemini | NL | нет |
| Автовыбор без LTE | NL и FI для сервисов | прежний для остальных | нет |
| Автовыбор с LTE | NL и FI | выбор по задержке для прочих | при отказе нужной страны прежний Поток → 32768 и 24000 → 4096 → 24000 |
| Обход №2 | NL и FI | правила в прямой группе, прежние веса | прежний CDN 4096 → 24000 |
| Обход №5 | NL и FI | как №2 | как №2 |
| Обход №8 | NL и FI | как №2 | как №2 |
| Лучший обход, Поток, №3, №4, №6 и №7 | без новых входов | без изменений | прежние CDN, ee-origin, прежние Host, SNI и пути |
| Одиночные VLESS | добавляется прямая FI | без доменных правил | прежние CDN |

Риски — неверный регион, перехват CDN, цикл при отказе, выдача до допуска. Проверки — тесты правил и синхронизации, разбор Xray, реальные запросы с проверкой выбранного выхода, имитация отказов, сравнение каталога и разрешений до и после. Откат каждой строки — выключить общий выпуск, вернуть выдачу пилота, затем убрать общее назначение FI и проверить таймер.

# Закрытая группа FI · 29 декабря 2026

## Расширение на три действующие платные подписки

Выполнено без изменения кода и перезапуска служб. Из 11 подходящих активных ключей выбраны три с подтверждённым платёжным идентификатором ЮKassa, статусами paid и applied, неистёкшим оплаченным периодом и активностью за сутки. У каждого две привязки устройств. Выполнены 15/15 проверок конфигураций Xray и 6/6 запросов через FI из PL до открытия выдачи. Для каждой привязки 16 → 17 профилей, четыре изменённых балансировщика, остальные 12 совпали, отдельный Поток сохранён. При сравнении пропущено только переменное значение download в счётчике.

После цикла 08:17 UTC статус синхронизации 0. Повторно совпали шесть выдач, все прежние группы и параметры ключей. В панели и списке допуска ровно семь, посторонних нет. Список для отката этой волны восстановлен из прежних трёх пар и сохранён на PL в .secrets/fi-turtle-pilot-before-paid-20261229.json с правами 0600. Откат не потребовался. Остаются вечерние проверки клиентами и решение владельца.

База dcb63120. По поручению владельца расширить с четырёх до семи ключей на pl-control и fi-turtle по той же согласованной таблице ниже. Схема, список профилей, веса и фильтры прежние. Включить только три пары с применённым платежом за текущий период на этот ключ, недавней активностью и устройствами. Исключить demo, дополнения, блокировки и всех прежних участников из выборки. Риски — ошибочный выбор ключа и выдача до авторизации. Проверить панель, отдельно назначить только FI новым участникам, подтвердить реальный трафик каждого до публикации. Затем атомарно расширить приватный список и сравнить выдачу шести привязок с кандидатами, проверить прежнюю группу и таймер. При ошибке вернуть прежний список и проверить снятие только новых назначений синхронизацией. Общего выпуска нет.

## Первая волна по скриншотам

Выпущено на PL, код a12aa946, согласованный объём 4a4fc582. Повторно прошли 84 теста pytest, staged diff проверен, выполнены push, fast-forward и перезапуск только arcvpn-subscription. Бот, подписка и таймер активны. Проверены назначение группы перед выдачей и сохранение после синхронизации в 08:04 UTC, статус 0. В первой волне доступ получили четыре человека, включая владельца. Старые группы, основные идентификаторы, срок, лимиты устройств и трафика совпали.

На PL Xray принял 15/15 конфигураций трёх новых участников. Для каждого проверены выход через адрес FI и HTTP 204, всего 6/6 запросов через ручной путь. При сверке между циклами менялась строка учёта трафика. В конечном сравнении исключено только значение download в subscription-userinfo. Все JSON, ссылки и остальные поля совпали с ожиданием на пяти существующих привязках и в генераторе для третьего участника без устройств. У каждого 17 профилей, 33 строки в декодированной выдаче, FI в четырёх группах и ручной Поток сохранён. Контроль владельца совпал, Поток скрыт. Временные файлы удалены. Отката не было. Следующий шаг — вечером проверить INCY, переключение приложений на мобильной сети, нагрузку и резерв №5. Массовая выдача закрыта.

Владелец подтвердил все строки ниже для трёх новых участников по скриншотам. Проверены три действующие пары и активные записи в панели. У третьего пока нет зарегистрированных устройств. Проверять его подписку через штатный генератор без импорта и выделения слота. Для двух других сверить выдачу всех пяти существующих привязок. В составе закрытой группы ожидаются четыре человека с владельцем. Общий доступ не согласован.

Подготовка до согласования объёма. Проверены две активные подписки и пять существующих привязок устройств. Контрольные выдачи стабильны, по 16 JSON-профилей и 32 ссылки. На копиях с ручной FI остаются все 16 исходных профилей, с балансировкой меняются ровно четыре. Оба варианта дают 17 профилей и 33 ссылки. Локально 84 теста pytest прошли. На PL Xray принял 10 из 10 конфигураций с новой FI на копиях. Контроль владельца через действующий ручной профиль дал ожидаемый адрес FI, HTTP 200 и 204. Временные файлы удалены. Реальная авторизация и туннели участников проверяются после выбора варианта, перед выдачей. Выпуска и отката пока не было.

База 039649dd на pl-control. Узел fi-turtle подключён, один участник. Цель — поэтапно добавить выбранные активные ключи, без массового выпуска. У двух запрошенных участников сейчас 16 профилей, включая ручной Поток. Доступ привязывается к точной паре учётной записи и действующего ключа. Личный фильтр владельца не наследуется. Узлы, параметры входа, LTE, квоты и таймеры не меняются.

| Профиль | Адрес и SNI FI | Ресурс и группа CDN для FI | Основной выбор и резерв | Вход и путь FI | Множитель | URL и UUID | Отказ и откат |
|---|---|---|---|---|---|---|---|
| Финляндия | fi.arccnet.space | нет | только FI | TCP 443 Reality без HTTP | 1 | прежние | ручной NL сохранён, убрать FI из выдачи |
| Автовыбор | fi.arccnet.space | нет | NL и FI по пингу → Поток → 32768 и 24000 → 4096 → 24000 | TCP 443 Reality без HTTP | 1 | прежние | при отказе FI остаётся NL, выключить балансировку FI |
| Обход №2 | fi.arccnet.space | нет | в прямой группе NL и FI по пингу → прежний CDN 4096 → 24000 | TCP 443 Reality без HTTP | 1 | прежние | как Автовыбор |
| Обход №5 | fi.arccnet.space | нет | как №2, прежние веса | TCP 443 Reality без HTTP | 1 | прежние | как Автовыбор |
| Обход №8 | fi.arccnet.space | нет | как №2, прежние веса | TCP 443 Reality без HTTP | 1 | прежние | как Автовыбор |
| Поток, Лучший обход, Ютуб без рекламы и остальные | прежние | прежние, ee-origin для CDN | прежние | прежние | прежние | прежние | без изменений |

Проверки — отказ при несовпадении пары, изоляция владельца и прочих пользователей, назначение группы штатным таймером до выдачи, проверка туннеля, сравнение JSON и ссылок до и после. При сбое выключить выдачу пилота, затем убрать соответствующие пары из списка и проверить снятие группы таймером. Мобильные проверки и решение о дальнейшем выпуске отдельно.

# Личная балансировка FI · 28 декабря 2026

Выпущено 3560340d. 82 локальных теста прошли, проверен staged diff, выполнены push, fast-forward на PL и перезапуск arcvpn-subscription. Кандидаты до выпуска совпали с четырьмя реальными профилями после выпуска. Владелец получает 16 JSON, обычные ссылки прежние, сравнение прочих профилей точное. Синхронизация прошла, в группе один пользователь. Ноды и квоты без изменений.

Из Москвы Xray разобрал все четыре профиля, на копиях пройден выбор FI, NL и резерва при имитации отказов. Первый прогон дал 30/32 ожидаемых HTTP. Единичный 404 на сайте Telegram через NL, при повторе 16/16 запросов через NL и FI успешны. При отказе обоих прямых путей таймаут на CDN №5, при повторе прежний вариант 7/8, новый 8/8. Без имитации на выпуске 8/8. Временные файлы и клиенты удалены, агрегаты в fi-turtle-evidence-20261228/balancer-*.log. Откат не потребовался. Остаются проверка на мобильном Билайне в INCY и наблюдение за резервом №5.

Согласовано владельцем только для своего ключа. Текущий CDN на NL в ee-origin без перепривязки. Прежние SNI cdn-de.arccnet.space, фронты и пути CDN сохраняются. Новая FI в CDN не входит.

| Профиль | Домен и SNI нового входа | CDN и группа FI | Основной выбор и резерв | Вход | Множитель | URL и UUID | При отказе и откат |
|---|---|---|---|---|---|---|---|
| Автовыбор | fi.arccnet.space | нет | NL и FI по пингу → Поток → 32768 и 24000 → 4096 → 24000 | TCP 443 Reality без HTTP | 1 | прежние | при отказе FI остаётся NL, отключить флаг |
| Обход №2 | fi.arccnet.space | нет | в прямой группе NL и FI по пингу → прежний CDN 4096 → 24000 | TCP 443 Reality без HTTP | 1 | прежние | тот же откат |
| Обход №5 | fi.arccnet.space | нет | как №2, прежние веса | TCP 443 Reality без HTTP | 1 | прежние | тот же откат |
| Обход №8 | fi.arccnet.space | нет | как №2, прежние веса | TCP 443 Reality без HTTP | 1 | прежние | тот же откат |
| Ручной CDN · Поток 32768 | cdn-de.arccnet.space | существующий ee-origin | скрыть только строку владельца | прежний XHTTP /api-lt-flush-32768/ | 1 | прежние | оставить Поток в балансировщиках, возврат отдельным флагом |
| Лучший обход, Ютуб без рекламы и остальные | прежние | прежние | прежние | прежние | прежние | прежние | без изменений |

База ee029237, pl-control. На входе 17 профилей владельца, один ручной fi-turtle. Цель — проверить добавление уже разрешённого подключения FI только к согласованным балансировщикам владельца. Состояние принимает только конкретный активный ключ. У остальных выдача прежняя. Не менять ноды, разрешения, CDN, квоты и таймеры. Проверить на копии JSON реальную передачу и выбор при отказах, неизменность всех прочих профилей, откат, синхронизацию и публичную выдачу. Риски — выбор недоступного маршрута, влияние на запасной путь и утечка в общий каталог. Откат — отключить флаг балансировки независимо от ручного профиля.

# Финляндия TurtleGuard · 28 декабря 2026

Дополнительный замер после внедрения. Владелец запросил установку Multitest и проверку IP. Установлен Multitest 3.5 из saveksme/multitest, SHA256 2193746135b502b0803dd00343480ef1c0279410c46e8fef22f389dff0cddc2a. run_iperf3_ru и run_sysbench_cpu завершились с кодом 0 со второй попытки. IPQuality IPv4 -p выдал LITE, код 1, полного скоринга нет. Три базы указали FI, YouTube GL=AE. Внешняя публикация отчёта отключена.

Два направления iPerf3 на МТС, FI → РФ / РФ → FI, 4 потока, 5 секунд. Москва 783/818, Казань 775/751, Петербург 806/800 Мбит/с. RTT 20,23/32,25/6,94 мс без потерь из 30 пакетов по городу. При максимуме много TCP-повторов, при 150 Мбит/с один за четыре замера Москва и Казань. Проверен профиль через Xray после нагрузки. IP выхода финский, Telegram и главная Gemini HTTP 200. Коммерческие маршруты, права доступа и балансиры не менялись. Без перезапусков. Откат не потребовался. Сырые логи хранятся локально в fi-turtle-evidence-20261228/multitest/FI-Multitest.zip. Дальше проверить Билайн в Казани и длительное поведение.

Результат — ручной доступ владельца включён. Владелец добавил A-запись. Оба NS и Москва подтвердили адрес. Ubuntu обновлена, SSH проверен по закреплённому ключу. BBR был включён. Certbot с автообновлением, локальный HTTPS 8443, вход TCP 443. Вход к агенту ограничен по IPv4 и IPv6 до старта Docker. Узел поднялся после перезагрузки, с Arc24 агент недоступен. Панель подтвердила 1 участника и 1 вход. Чужие права не менялись.

43 теста pytest прошли. Проверены diff и выпуск 983f6b48, push и fast-forward на PL. Перезапущен только arcvpn-subscription. До включения FI профили совпали, после включения добавлен один профиль и одна VLESS ссылка. 16 прежних JSON и все прежние ссылки совпали, группа сохраняется после таймера. Проверка фильтра ID на копии состояния исключила постороннего пользователя. Проверена загрузка из реальной подписки через Xray 26.11.9 в Москве с заменой локальных портов. Выход FI, ответы Telegram и Google и двусторонняя передача успешны. Временный клиент и тестовые конфигурации удалены.

Повторные 200 ICMP из Arc24 без потерь, FI p50 15,6 и p95 16,2 мс, NL 45,2 и 46,3 мс. Прямой туннель с тестовым HTTP-сервером Cloudflare на 1, 3 и 6 потоках дал 20/20 полных передач. В первом одиночном тесте 6,8 и 4,2 Мбит/с, в трёх повторах на больших файлах 137–152 и 32–36. На шести 280 и 39 Мбит/с в направлениях к клиенту и от клиента. Всего 26/26, контроль 48/48 HTTP 204, медиана 140 мс, p95 789 мс. За 42 секунды vmstat steal 0%, min idle 93%, перезапусков нет. Локальные агрегаты рядом с worktree в fi-turtle-evidence-20261228. Пропускная способность порта, работа INCY на мобильном Билайне и многодневная стабильность этими тестами не подтверждены. Следующий шаг — наблюдать личный профиль в вечерние пики. Расширение только по отдельному решению. Откат не потребовался.

Владелец подтвердил ключ SSH и согласовал отдельную выдачу только себе. Цель — проверить fi-turtle на новой VPS в Хельсинки, затем ручной тест. База 43bce7df. Глобальное расширение отложено. Не менять существующие пути, мосты, CDN, WARP, UDP и балансы.

| Профиль | Адрес клиента | CDN / группа | Основной / резерв | Host и SNI | Вход и путь | Множитель | Ссылки | При сбое | Откат |
|---|---|---|---|---|---|---|---|---|---|
| 🇫🇮 Финляндия только владельцу | fi.arccnet.space | нет / нет | 217.60.134.95 / нет | fi.arccnet.space | VLESS Reality TCP 443, без HTTP пути | 1 | текущие URL и UUID | ручной выбор NL | отключить выдачу FI, снять доступ и остановить FI |
| Текущие профили, включая оба балансира | без изменений | без изменений | без изменений | без изменений | без изменений | без изменений | прежние | прежнее поведение | не меняются |

Проверки — новый хост и DNS, ресурсы и часы, сертификат, закрытый агент, отдельные ключи, привязка Remnawave, владелец после синхронизации, выдача JSON и ссылок, отсутствие FI в контрольном профиле, туннель и загрузка ступенями из Москвы. Контроль потерь, CPU, памяти и ошибок. Остановить рост нагрузки при деградации. Разделить серверную и мобильную проверку. Риски — новый маршрут, ограниченные ресурсы и расхождение рабочей ветки. Выполнять релиз из отдельного worktree.

# Синхронизация иллюстраций в телефоне на лендинге

База eb5e6e4d. При фронтальном положении в Chrome на 1440 и 390 у телефона остались старые модели с подставками. Причина — отдельная текстура handset.webp, используемая в LandingScene в WebGL и в резервной отрисовке. Цель — в двух карточках показать те же «Щит» и «Волну», что в главной кабинета. Остальной интерфейс и всё за пределами двух локальных областей текстуры, анимация, размеры, прозрачность, логика и личный кабинет остаются прежними.

Проверка — до/после, размер 1233 × 2553, совпадение остальных пикселей, повторяемая генерация из двух WebP кабинета, Chrome на 320, 390, 768, 1440, 1920, WebGL, резервный Canvas, прокрутка в обе стороны, Playwright, сборка и публичные ресурсы. Откат отдельным коммитом с прежним входом и текстурой. Результаты в C:/Users/babay/.codex/worktrees/arcvpn-cabinet-qa-20261220/admin-theme-dec/PhoneSync-1798393054849.

До публикации в Chrome использовался handset-Dos4L0eh.webp. Снимки в before/. Скрипт render_handset_cards.py --check обнаружил расхождение, после сборки проверка прошла. Сравнение декодированных кадров подтвердило неизменность всех пикселей за пределами двух областей и альфа-канала на всём холсте. Размер 1233 × 2553, WebP lossless 313408 байт вместо 341246. В candidate/ проверены ракурсы с исходными данными и те же размеры устройства. Обновлён эталон landing-mobile.webp. npm run typecheck, изолированная сборка Vite, Chrome Playwright landing.spec.ts — 20/20.

Опубликован cee21cda. Проверены staged diff и --check, выполнены push main и pull --ff-only на pl-control с eb5e6e4d. При сбое MCP использован ssh_exec.py со строгой проверкой ключей. Статический выпуск, службы active без перезапуска. GET /, /app/, /health и прежняя текстура — HTTP 200. Все 9 новых ресурсов совпадают побайтно. В live/ снимки Chrome при 320, 390, 768, 1440, 1920, включая резервный режим при 320 и 1440. При развороте и обратной прокрутке устройство использует handset-DGx7Y-Rj.webp. Итоговое сравнение ArcVPN-Phone.png, ракурсы в live-mobile.png. Физические смартфоны не проверялись. Откат не потребовался. При следующей замене проверить обе карточки до сборки.

## 2026-12-27. Новые соединения Telegram в Автовыборе

Цель — проверить, почему при активном X на 4G+ Telegram мог ждать соединения, сравнить с «Лучшим обходом» и двумя обезличенными разборами конкурентов. Исходная версия pl-control 45d8a493. Проверяем конечную выдачу subscription_api.py, monitoring, штатные клиентские тесты в scripts/ops, агрегации nl-royale и изолированный Xray. Не меняем ноды, аккаунты, доступ, ссылки, UUID, лимиты, DNS, ручные профили или сторонние системы. Не переписываем трафик Telegram на LTE без согласования. Никаких клиентских данных в отчётах.

Приёмка. Сопоставить домены и IP пяти DC с правилами обоих профилей. Сравнить старт, штатную работу и отказ новых соединений при сохранении старого соединения. Раздельно проверить реальные ответы MTProto и HTTPS, выбор выхода, время перехода и восстановление. Для кандидата проверить влияние на частоту запросов, отсутствие циклов и неизменность пользователей без LTE. Для выпуска сверить Happ, INCY и службы. Успех в лаборатории не доказывает причину на телефоне. Риск — ложное переключение на платный резерв или долгое сохранение устаревших измерений. Изменение приоритета или публичного контракта только после принятой таблицы. Откат — завершить временные процессы, убрать созданные для них файлы, при выпуске вернуть конкретный коммит через ff-only и перезапустить только службу подписки.


### Схема 25 декабря сохраняется. Кандидат на 27 декабря

Проверяем только момент, когда клиент узнаёт о сбое. Все адреса, правила, уровни резерва и параметры доступа прежние. Полученный по HTTPS каталог Happ и INCY, маршруты NL и пути CDN сверены с принятым состоянием 25 декабря. Источник по последней проверке Yandex, изменений в облаке не планируется.

| Профиль | Хост клиента | CDN / группа | Источник, запасной | Host / SNI | Путь, порт | Множитель | Ссылка | При сбое | Откат |
|---|---|---|---|---|---|---|---|---|---|
| Автовыбор с LTE | nl.arccnet.space | нет | NL 89.248.65.242 | nl.arccnet.space | TCP 443 | 1 | прежняя | при неудаче проверки auto-cdn-stage | прежний наблюдатель |
| Автовыбор с LTE | cdn-de.arccnet.space | Yandex cdn-de / ee-origin | тот же NL, без нового источника | origin.arccnet.space / cdn-de.arccnet.space | /api-lt-32768, 10015 | 1 | прежняя | leastPing вместе с 24000 | прежний наблюдатель |
| Автовыбор с LTE | 188.72.112.1 | тот же | тот же | те же | /api-lt-test-24000, 10013 | 1 | прежняя | leastPing вместе с 32768, без данных cdn-safe | прежний наблюдатель |
| Автовыбор с LTE | cdn-de.arccnet.space | тот же | тот же | те же | /api-lt-test-4096, 10012 | 1 | прежняя | после отказа пары, затем cdn-safe | прежний наблюдатель |

Вариант для согласования — регулярный параллельный observatory GET с той же целью и 5 с на ответ, пауза 12 с между раундами. Вариант экономии — тот же наблюдатель с паузой 20 с. Остальные профили, включая «Лучший обход», без изменений.

### Итог локальной диагностики, без выпуска

Владелец уточнил INCY, Казань, Билайн, около полудня 27 декабря. Дал указание пока не выпускать. Обе версии наблюдателя остались экспериментами в памяти. В main и на pl-control код не менялся. Таблица выше описывает существующий порядок. Активен прежний burstObservatory 20 с × 2, тайм-аут 5 с. Временные процессы и их файлы на msk-arc24 удалены, на NL временный клиент закрыт. Восстановление конфигурации не требуется. Проверены active служб бота и подписки, 200 /health, 204, active nginx и нулевой счётчик перезапуска remnanode.

- Проверено окно 08:30–09:30 UTC. По node_availability_samples у NL 11/11 healthy, sar CPU idle 77,43%, ошибок и сбросов eth0 нет. Билайн в lte_operator_probe_results с 25 декабря 16:02 UTC семь раз unknown в Орле. В Казани измерений нет. Точный диагноз на телефоне остаётся открытым.
- По HTTPS с действующим адресом устройства INCY и Happ выдают одинаковые 15 профилей. Пять DC Telegram не попали под direct. Профиль DNS публичного процесса отличается от автономного генератора. Для проверок использовать публичный JSON. INCY применяет Ferrum. Стенд Xray 26.9.9 на msk-arc24 с геофайлами INCY Desktop имитирует поведение профилей, не заменяет проверку Android.
- Копия публичной выдачи INCY, временный TCP-посредник перед NL отклоняет новые соединения и сохраняет старые. Открытый x.com/robots.txt продолжал возвращать 200. Новые MTProto каждые 5 с, после семи ошибок первый ответ через 35 с на 32768, эксперимент с паузой 12 с через 15 с. Возврат на NL через 36 и 9 с по началу попытки. В другой исходной серии все 23 попытки за 66 с не прошли. При трёхсекундном сбое более чувствительный наблюдатель временно расходовал LTE. До получения данных при отказе 24000 первая попытка может сорваться. Сравнение генератора без LTE 7/7 одинаковы, с LTE меняется только наблюдатель в первом из 15. Pytest с тестовой БД и подстановкой кандидата 124 passed. Не применён.
- Проверены агрегаты DripStore и Hell VPN из снимков 24–25 декабря. В первом универсальном профиле 56 адресов в 17 сетях и 29 в 14 соответственно. У ArcVPN один общий источник. Одинаковая неисправность источника остаётся общей для всех вариантов.
- После прогрева проверено по 5 ответов MTProto на четырёх маршрутах, 20/20. В той же серии 29 183 и 65 536 байтов при лимите 5 с прошли на NL 12/12, 32768 9/12, 24000 и 4096 по 6/12. На NL Xray 26.7.28 локальный Nginx 18/18, внешний CDN 11/18. Из ста дополнительных проверок при паузе 1,7 с внутри ответа продолжение запроса на том же соединении помогло 15/15, отдельное 0/7, ожидание ещё 3,4 с 0/17. Это признак задержки данных, источник не установлен. Проблема воспроизводится независимо от Казани. Следующий шаг — сверить время последней порции до и после CDN без изменений пользовательских путей.
- Артефакты только локально в C:/Users/babay/.codex/visualizations/2026/12/24/01a2a885-3b8d-78a1-84cd-e762d5177aa0/ArcVPN-INCY-2712.md и соседних CSV, патч auto-health-2712.patch и неотправленный черновик. Публикация, production pull и перезапуски отложены по указанию владельца.

### Проверка завершения ответов на локальных копиях

Цель — сравнить обычный профиль и совместное использование туннеля несколькими соединениями. Только изолированный клиент на loopback nl-royale и действующая выдача INCY владельца через pl-control. Без изменений профилей, нод, CDN и публикации. Приёмка — завершение ответов по полному размеру, сравнение с контролем, повторная серия на других путях, учёт накладных расходов, отсутствие оставшихся процессов. Риск — ошибочное обобщение локального эффекта на телефон. Откат — завершение временных клиентов, прекращение тестов.

Диагностика f6a2dbae, только локально. В scripts/ops/cdn_transfer_probe.py добавлен --tail-rounds от 1 до 3, без флага дополнительных запросов нет. Один раунд на один путь запрашивает 189438 байтов полезных данных без учёта накладных расходов. Pytest для cdn_transfer_probe, cdn_priority, auto_cdn_reserve, cdn_fallbacks и cdn_connections — 27 passed. На NL через тот же код tail_series, два раунда и один в обратном порядке маршрутов, тайм-аут 10 с. Через CDN обычный HTTP/1.1 внутри туннеля 10/18, Connection close 18/18. Локально через Nginx 12/12. На 32768, 4096 и 24000 без close соответственно 3/6, 2/6 и 5/6. Серии 1 и 2 отдельно — пробные клиентские изменения не устранили сбой, с Mux обе попытки установки TLS завершились ошибкой. Серия 4 остановилась до измерений из-за пропуска импорта в обвязке, заменена серией 5. Нельзя переносить Connection close на внешний XHTTP или TLS приложений. Не определено место задержки. Проверены active nginx, remnanode running, рестартов 0, тестовых Xray 0. Откат не потребовался. Выпуск остаётся отложенным. Следующий шаг — сверить время последней порции ответа на границе CDN и источника по отдельному диагностическому запросу. CSV C:/Users/babay/.codex/visualizations/2026/12/27/01a2b90c-2efe-79b1-97d7-525367dc9460/CDN-results.csv.

### NL, проверка потоковой передачи внутри действующего диагностического префикса

Исходный Nginx ebf1dcc7, proxy_buffer_size 1536, postpone_output 0. На время опыта отдельные непредсказуемые URI под существующим /__arcvpn-nl-origin-, только к тому же локальному 10015 через подстановку исходного префикса. Клиент — временная копия выданного владельцу 32768. Цель — проверить HTTP framing, размер порций на выходе источника, время прихода и байты для открытого соединения. Публичная топология, вся пользовательская таблица выше, привязки, штатные обработчики, URL, DNS, CDN, служба и подписки неизменны. Только graceful reload после nginx -t. Откат — отдельный сторож, проверка хеша перед возвратом оригинала, контроль active и совпадения файла. Риски — ложный эффект другой точки CDN, ошибочный URI, неполное завершение теста. Проверить локальный и публичный контроль, реальные передачи, исключить варианты с TLS/502, без данных пользователей в логах.

Кандидат после парных прогонов — изолированный сервис scripts/ops/cdnflush на loopback, только GET к трём фиксированным локальным маршрутам. Отправка двух пустых блоков gzip после затишья без изменения данных приложений, исключительно при согласованном gzip. Проверить декодирование, закрытие, ограничение очереди, обход без gzip, новые и большие загрузки, Telegram и отправку. Временный исполняемый файл удалять. Не оставлять службу на ноде. Промышленное включение только по отдельному решению.

## CDN flush pilot · pending owner approval

| Scope | Path | Rollback |
| --- | --- | --- |
| Owner-only extra INCY test profile | Isolated CDN prefix → NL nginx → loopback cdnflush for streaming GET → same 32768 upstream. Other methods direct. | Remove test profile, drain test connections, restore nginx, stop relay |
| Production Auto, Best, manual, all other users | Unchanged including timers, URLs, limits and existing routes | No action |

Acceptance before wider rollout requires real INCY on mobile, cold connections and idle resume, plus overload and relay outage tests. No wider rollout authorized.

CDN lab 27 Dec · scripts/ops/cdnflush. NL 84/84 before Rewrite change. Moscow Xray 26.9.9 after Rewrite and cancellation handling 84/84 across three experimental paths vs stock 32768 GET 14/21, POST 2/2, MTProto 5/5. run20/run21 and ArcVPN-Moscow.csv in local visualization folder 01a2b90c-2efe-79b1-97d7-525367dc9460. Moscow exited 0. NL guard exited 1 after stdin EOF, restore confirmed by full nginx checksum, active nginx and running node with zero restarts. Relay stopped. Go tests x5 and vet passed. No public release. Owner pilot pending. Leave 12 s observer on hold.

Owner clarified approval for an INCY-only extra profile and requested LatencyLab. No fleet promotion. The live single path #7 matches the measured outbound except for its tag.

| Visible profile | Client hostname | CDN resource | Origin group | Active / backup | Host and SNI | Inbound and path | Multiplier | Public URL impact | Failure behavior | Rollback |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CDN · Тест 32768 | cdn-de.arccnet.space | existing, unchanged | same NL as live #7 | nginx → loopback 19368 / original 10015 | inherited #7 | private diagnostic prefix mapped to 32768 | 1 | none | original upstream on connect error or overload before headers, #7 stays selectable | remove owner gate, restore site, drain, stop service |

Check unchanged original 15 profiles, absence for other clients and no entitlement, one new trial, actual tunnel, bounded provider comparison, service health. Existing operator monitor and user quotas remain unchanged. No general rollout.

Owner superseded pilot scope with explicit production release, both balancers and 12 s observer, accepting earlier LTE use. Before enabling for everyone validate isolated nginx fallback, monitor comparison and real Xray.

| Profile | Destination / resource / origin | Active / backup | Host / SNI / inbound | Multiplier and URLs | Failure / rollback |
| --- | --- | --- | --- | --- | --- |
| New manual CDN for existing #7 entitlements | same live #7 CDN and NL, no DNS edits | relay / direct loopback | inherited cdn-de.arccnet.space → new path to 10015 | 1, same URL | remove gate, then drain |
| Auto with LTE | same NL first, concurrent 12 s observer, then existing CDN plus new path | leastPing, existing 4096 reserve and safe 24000 fallback | unchanged plus same new path | 1, same URL | revert observer, disable new path |
| Best with LTE | existing pool plus new path | same leastPing and reserve | as above | 1, same URL | disable new path |

Pre-release MSK run22: equal membership failed Best 2/3 download completions. Live Best uses leastLoad, Auto uses leastPing. Proposed ordered alternative below uses the same origin, port, identity, quota, hostname, subscription links and manual entries as the preceding approved table.

| Profile | Primary | On failure | Rollback |
| --- | --- | --- | --- |
| Auto with LTE | NL (12 s observer) → stream 32768 | original pair 32768/24000 → 4096 → original safe default | disable stream gate |
| Best | stream 32768 | original leastLoad pair → 4096 → original safe default | disable stream gate |

If stream lacks measurements, preserve the original fallback pool. No additional origin or DNS changes.

NL deployment, compared backup hash ebf1dcc7 and new site 0f750a51. New public /api-lt-flush-32768/ only, nginx map GET to 19368, backup 10015. Only this route adds a relay. Old path retained. Tested intentional stop before exposure: two Telegram DCs reached via backup, one GET stalled on legacy tail; after restart 2/2 and 8192/8192 bytes. Binary checksum 5622b81522b33d500da4a81c61d912665fc63825498e4b756dd3d2c651b01519. Unit memory limit 160 MiB, CPU 50%, 256 active requests. No remnanode restart.

LatencyLab Orel via project operator account, observed quota 97→92. Final public path reported successful checks T-Mobile 513 ms, MegaFon 1323, MTS 479, T2 531. Beeline omitted from operator results including standalone check. No Kazan inference. MSK Xray run23 on ordered copy passed 34/34 across Auto, Best and new manual. run24 forced failures on copies, all 15 MTProto handshakes successful. Automatic rollout scope is JSON full profiles with existing 32768 entitlement. Keep old paths for cached clients.

2026-12-28 · Live CDN streaming and Auto. Supersedes earlier holds on this release. Runtime 5dcc806731f4 following 5e120bfc0b97, pushed main and pulled ff-only on pl-control. Only arcvpn-subscription restarted there. Public owner INCY response 15→16, all prior items except Auto and Best unchanged. Full JSON profiles with an existing eligible 32768 route get CDN · Поток 32768 plus a measured choice in each group. Auto NL first, concurrent 12 s observer. Best uses leastLoad. Original 4096 reserve and safe fallback retained. Enabled .secrets/cdn-flush.enabled. Owner subsequently approved priority after testing. Both .secrets/cdn-flush.preferred and .secrets/cdn-flush.enabled are active. Auto uses NL first, then stream. Best uses stream first. Both retain the original pool, 4096 and safe fallback. Preserve existing client URLs and LTE accounting. No WARP or purchases.

NL nginx site 0f750a51 with /api-lt-flush-32768/ → loopback arcvpn-cdnflush.service (19368) → original 10015. GET backup direct 10015 on unavailable relay, other methods direct. Original site saved at /root/arcvpn-flush-original.conf on NL. Keep new location for cached clients on rollback. Runbook scripts/ops/cdnflush/README.md. No client credentials in artifacts.

Verification: 76 targeted Python tests with temporary sqlite settings and project dependencies, Go unit tests x5 and vet. Public checker profile_ok, monitoring variant and five probe paths valid, subscription/bot/nginx active, NL service active/enabled, 0 restarts and node running. MSK run25 from actual published profiles 33/34: Auto 9/9, stream 16/16, Best 8/9 incl. HTTP 200 timeout after 27936 of 29000 bytes. Equal membership can still select a legacy path. Priority on isolated copy 34/34 plus forced fallback 15/15 MTProto. Beeline and physical INCY in Kazan unverified. Final published priority run26 from MSK passed 41/41 (Auto 9, Best 16, stream 16). Owner reports flawless mobile use after rollout, without specifying the operator, location or profile. Keep the current order and track incomplete responses separately from ping. Local report ArcVPN-CDN.md and ArcVPN-Moscow.csv under 01a2b90c-2efe-79b1-97d7-525367dc9460.

## 2026-12-28 · Read-only AI route comparison

Goal: compare two supplied DripStore AI profiles and their declared routes with the current NL profile. No change to public config, DNS, paths, accounts, prices or nodes. No purchases. Bounded use of supplied subscription on owner MSK machine, isolated client on loopback, private inputs in memory, no third-party submission of configuration. Distinguish public ASN registration, observed egress, access to public pages and authenticated product availability.

Acceptance: identical small transfers and response timings, repeatable samples, completed byte counts and failures, note source/network and sample sizes, check effective routing where feasible, evaluate provider policies from current sources. Label Kazan as unavailable if no suitable measurement path. Bound usage; remove test client after execution. Keep sanitized metrics locally and record limitations.

Completed with explicit limits. Moscow Xray 26.9.9 on 28 Dec 2026 using supplied subscription. Five declared AI routes plus our NL. All 36 transfers matched (4 MiB download and 1 MiB upload, three rounds per route). Median kernel TCP RTT Arc NL 47.3 ms, IWI NL 47.6, XServer PL 59.1. CF first byte medians 234 / 203 / 255 ms. First response of public Gemini page 368 / 341 / 452 ms. No account login, model output or phone test. Cloudflare trace showed WARP for 15/15 checks on external profiles and off 3/3 on ours. Google Terms showed RU for Poland and Arc, GB for IWI NL. Other targets may use different exits. Both AI profile routing tests sent Gemini to PL. NotebookLM also selected PL even at 132 s in auto. AI tags only were observed in isolated client; unrelated outbounds disabled in the copy. Two Globalping rounds against public XServer Looking Glass sites and Arc NL only, 288/288 responses. Kazan pooled median PL 67.2 ms, Arc NL 55.5 ms. No Beeline claim. CF meta unavailable; public Claude checks returned challenge. Test temp directories remaining on MSK: zero. No config, billing or topology changes. Local ArcVPN-Drip-AI.html, ai-measurements.csv and ai-public-ping.csv in 01a2b90c-2efe-79b1-97d7-525367dc9460. Verified file counts, no access URI/UUID or HWID, and recomputed medians from CSV. No purchase recommendation from these measurements alone.
