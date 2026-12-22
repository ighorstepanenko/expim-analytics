# Задание 1. Архитектура и структура данных

## 1. Схема архитектуры

```mermaid
flowchart LR
    subgraph Sources["Источники данных"]
        OZ[Ozon Seller API]
        WB[WB Statistics API]
        MAN[Ручной ввод / 1С / Excel]
    end

    subgraph Integration["Слой интеграций"]
        SCH[Планировщик<br/>скользящее окно 30–90 дней]
        AOZ[Адаптер Ozon]
        AWB[Адаптер WB]
        RAW[(raw_events<br/>сырые ответы + хэш)]
        NORM[Нормализация<br/>единый формат операций]
    end

    subgraph Core["Ядро: единые данные"]
        REF[(Справочники<br/>products · marketplaces · product_listings)]
        FACTS[(Факты<br/>purchases · sales · returns · expenses)]
        LEDGER[FIFO-леджер<br/>пересчёт по товару]
        DERIVED[(Производные<br/>fifo_allocations · return_costs)]
    end

    subgraph Modules["Модули"]
        REP[Отчёты P&L<br/>db/reports.sql]
        API[REST API FastAPI]
        UI[Веб-интерфейс руководителя]
        NEXT[Будущие модули:<br/>закупки, склад, ИИ-агенты, налоги]
    end

    OZ --> AOZ
    WB --> AWB
    SCH --> AOZ & AWB
    AOZ & AWB --> RAW --> NORM
    NORM -- "upsert по (площадка, external_id)" --> FACTS
    MAN --> FACTS
    REF --- FACTS
    FACTS -- "событие: изменился товар X" --> LEDGER --> DERIVED
    FACTS & DERIVED --> REP --> API --> UI
    FACTS & DERIVED -.-> NEXT
```

**Слои:**
- **Интеграции.** Знают про форматы площадок и больше ни про что. Сохраняют ответы как есть и переводят их в единый формат.
- **Ядро.** Справочники, факты и производные расчёты. Не знает, откуда пришли данные.
- **Модули.** Читают ядро (отчёты, UI, будущие агенты) или пишут в него свои факты через единый API.

### Структура кода

```mermaid
flowchart TD
    API["app/api<br/>эндпоинты, схемы запросов, зависимости"] --> SVC
    SVC["app/services<br/>сценарии: ledger, operations, reports, sync, seed"] --> DOM
    SVC --> REPO
    SVC --> INT["app/integrations<br/>адаптеры Ozon / WB"]
    REPO["app/db<br/>соединение, схема, репозитории (весь SQL)"] --> DOM
    INT --> DOM
    DOM["app/domain<br/>FIFO, деньги, бизнес-ошибки<br/>(без БД и HTTP)"]
```

| Слой | Что лежит | Чего там нет |
|---|---|---|
| `app/domain` | FIFO как чистая функция, деньги в копейках, бизнес-ошибки | БД, HTTP, внешние зависимости |
| `app/db` | Соединение, создание схемы, репозитории: `facts` (справочники и факты), `ledger` (производные данные FIFO), `imports` (журнал загрузок), `reports` (запросы из `db/reports.sql`) | Бизнес-правила |
| `app/services` | Сценарии: пересчёт FIFO, ручные операции с проверками, отчёты, синхронизация, загрузка тестовых данных | SQL, HTTP |
| `app/integrations` | Контракт `MarketplaceAdapter` + `MarketplaceClient`, реестр адаптеров, адаптеры Ozon/WB, mock-клиент | Знание о БД |
| `app/api` | Эндпоинты (разбор запроса → вызов сервиса), схемы запросов, зависимости (соединение, «сегодня»), бизнес-ошибки → HTTP-коды | Расчёты |

- Зависимости направлены только вниз.
- Правила проверяет тест `tests/test_architecture.py`: какие слои кого импортируют и что SQL встречается только в `app/db`.
- «Сегодня» передаётся явно через FastAPI-зависимость `get_today`. В тестах дата подменяется через `dependency_overrides`, поэтому результат не зависит от дня запуска.
- **Новый модуль** (например, закупки у поставщиков) добавляет:
  - свой репозиторий в `app/db/repositories`;
  - сервис в `app/services`;
  - роутер в `app/api`;
  - существующие файлы при этом не меняются.

## 2. Сущности и связи

```mermaid
erDiagram
    products ||--o{ product_listings : "идентификаторы на площадках"
    marketplaces ||--o{ product_listings : ""
    products ||--o{ purchases : "партии"
    products ||--o{ sales : ""
    marketplaces ||--o{ sales : ""
    sales ||--o{ returns : "возвраты по продаже"
    sales ||--o{ expenses : "комиссия, логистика, реклама"
    returns ||--o{ expenses : "обратная логистика"
    marketplaces ||--o{ expenses : ""
    sales ||--o{ fifo_allocations : "из каких партий"
    purchases ||--o{ fifo_allocations : ""
    returns ||--o{ return_costs : "сторно себестоимости"
    purchases ||--o{ return_costs : ""
    marketplaces ||--o{ import_batches : ""
    import_batches ||--o{ raw_events : ""

    products {
        int id PK
        text sku UK
        text name
    }
    marketplaces {
        int id PK
        text code UK
        text name
    }
    product_listings {
        int id PK
        int product_id FK
        int marketplace_id FK
        text external_sku
    }
    purchases {
        int id PK
        int product_id FK
        date purchase_date
        int quantity
        int unit_cost_kop
    }
    sales {
        int id PK
        int marketplace_id FK
        int product_id FK
        text external_id
        date sale_date
        int quantity
        int unit_price_kop
        text payload_hash
    }
    returns {
        int id PK
        int sale_id FK
        text external_id
        date return_date
        int quantity
        text disposition
    }
    expenses {
        int id PK
        int marketplace_id FK
        int product_id FK
        int sale_id FK
        int return_id FK
        text expense_type
        int amount_kop
    }
    fifo_allocations {
        int id PK
        int sale_id FK
        int purchase_id FK
        int via_return_id FK
        int quantity
        int unit_cost_kop
    }
    return_costs {
        int id PK
        int return_id FK
        int purchase_id FK
        int quantity
        int unit_cost_kop
    }
    import_batches {
        int id PK
        int marketplace_id FK
        text status
        text stats_json
    }
    raw_events {
        int id PK
        int batch_id FK
        text entity
        text external_id
        text payload_json
        text payload_hash
    }
```

Полный DDL с ограничениями и индексами — [`db/schema.sql`](../db/schema.sql).

| Сущность | Назначение |
|---|---|
| `products` | Внутренний товар — единая точка, к которой привязано всё остальное |
| `product_listings` | У одного товара разные ID на площадках (Ozon `offer_id`, WB `nmID`). Интеграции находят товар только через эту таблицу |
| `purchases` | Поступление = партия FIFO. Один товар закупается много раз по разным ценам |
| `sales` | Продажа на конкретной площадке. `UNIQUE(marketplace_id, external_id)` защищает от дублей |
| `returns` | Возврат ссылается на продажу. `disposition`: вернуть в остаток / списать как брак |
| `expenses` | Расходы с типом. Привязаны к площадке и, если возможно, к товару, продаже или возврату |
| `fifo_allocations` | Производная: какая партия и по какой цене ушла в какую продажу |
| `return_costs` | Производная: сколько себестоимости снято возвратом |
| `import_batches`, `raw_events` | Журнал загрузок и сырые ответы API: аудит, повторная обработка, отладка |

## 3. Как связаны поступления, товары, продажи и финансы

```mermaid
flowchart LR
    P1["Поступление 01.12<br/>Товар А · 1 шт × 800"] --> A1
    P2["Поступление 03.12<br/>Товар А · 3 шт × 1000"] --> A2 & A3
    S1["Продажа Ozon 05.12<br/>2 шт × 1500"]
    S2["Продажа WB 06.12<br/>1 шт × 1500"]
    A1["allocation: 1 × 800"] --> S1
    A2["allocation: 1 × 1000"] --> S1
    A3["allocation: 1 × 1000"] --> S2
    E1["Расходы Ozon:<br/>300 + 100 + 150"] --> S1
    E2["Расходы WB:<br/>150 + 50 + 100"] --> S2
    S1 --> PNL["P&L: выручка − себестоимость − расходы − списания"]
    S2 --> PNL
```

- **Факты отделены от расчётов.** Поступления, продажи, возвраты и расходы — это факты, их меняют только источники. Себестоимость продажи хранится в производной таблице `fifo_allocations`.
- **FIFO — детерминированная функция от фактов** ([`app/domain/fifo.py`](../app/domain/fifo.py), без БД). При любом изменении фактов товара его аллокации пересчитываются заново в той же транзакции. Поэтому изменения задним числом (продажа, возврат, корректировка цены) всегда дают корректный результат.
- **Некорректное изменение отклоняется целиком.** Если продажа задним числом оставляет без остатка более позднюю продажу, транзакция откатывается.
- **Возврат** сторнирует себестоимость своей продажи, начиная с последней списанной партии. При «вернуть в остаток» единицы снова становятся партией со своей исходной ценой. При «брак» себестоимость уходит в списания.
- **Отчёт** — один SQL-запрос, который агрегирует факты и производные данные по товару и площадке ([`db/reports.sql`](../db/reports.sql), запрос `pnl`). Каждую цифру можно раскрыть до операций (запросы `*_ops`).
- **Деньги** хранятся в копейках (`INTEGER`), чтобы избежать ошибок округления float.

## 4. Интеграция с API Ozon и Wildberries

```mermaid
sequenceDiagram
    participant S as Планировщик
    participant A as Адаптер (Ozon/WB)
    participant MP as API площадки
    participant DB as БД
    participant L as FIFO-леджер
    S->>A: синк за окно «последние 30 дней»
    A->>MP: запросы с пагинацией, учётом rate limit и ретраями
    MP-->>A: postings / returns / финотчёт
    A->>DB: import_batch + raw_events (как есть)
    A->>A: нормализация в единый формат, маппинг ID через product_listings
    A->>DB: upsert по (marketplace, external_id), сравнение payload_hash
    Note over DB: новый → insert · тот же хэш → skip · другой хэш → update
    A->>L: пересчитать затронутые товары
    L->>DB: fifo_allocations (в той же транзакции)
    A->>DB: import_batch.status = success, статистика
```

- **Явный контракт интеграции** ([`app/integrations/base.py`](../app/integrations/base.py)). Две независимые части:
  - `MarketplaceClient` — откуда берутся сырые ответы. Сейчас это `MockClient`, он читает `data/mock_api/`. Потом его заменит `HttpClient` с токеном, ретраями, rate limit и пагинацией.
  - `MarketplaceAdapter` — как ответы конкретной площадки превращаются в единый формат (`NormalizedSale`, `NormalizedReturn`). Реализации: `OzonAdapter`, `WildberriesAdapter`.
- **Реестр адаптеров** ([`app/integrations/registry.py`](../app/integrations/registry.py)). Адаптер регистрируется декоратором `@register`. Сервис синхронизации обходит все зарегистрированные адаптеры и не знает их по именам. Остальная система не знает, с какой площадки и каким транспортом пришла операция.
- **Идемпотентность.** Ключ — `(marketplace_id, external_id)` плюс хэш нормализованного содержимого. Повторная загрузка ничего не меняет. Изменённая операция обновляется, затронутые товары пересчитываются.
- **Изменения задним числом.** Каждый запуск перечитывает скользящее окно (например, 30 дней), а не только «новое». Раз в месяц перечитывается финальный отчёт о реализации за закрытый период.
- **Сырые ответы** (`raw_events`) хранятся, чтобы разбирать спорные цифры и переобрабатывать данные после исправления адаптера без повторных запросов к API.
- **В прототипе** API имитируется файлами `data/mock_api/*.json`, синхронизация запускается кнопкой в UI (`POST /api/sync`). Окно загрузки — последние 30 дней (`SYNC_WINDOW_DAYS`).

### Как подключить новую площадку (пример: Яндекс Маркет)

1. Создать модуль `app/integrations/yandex_market.py` с классом адаптера:

   ```python
   @register
   class YandexMarketAdapter(MarketplaceAdapter):
       code = "ym"

       def fetch(self, date_from: date, date_to: date) -> FetchResult:
           orders = self.client.get("/campaigns/{id}/orders", {"fromDate": ..., "toDate": ...})
           return FetchResult(sales=[...], returns=[...])  # перевод в единый формат
   ```

2. Импортировать модуль в `app/integrations/__init__.py`.
3. Добавить строку в справочник `marketplaces` и сопоставить SKU площадки с нашими товарами в `product_listings`.

Синхронизация, FIFO, отчёты и интерфейс не меняются: новая площадка сразу появляется в P&L, в разрезе по площадкам и в детализации. Это проверяет тест `test_new_marketplace_plugs_in_without_changing_sync_or_reports` в [`tests/test_integrations.py`](../tests/test_integrations.py): тестовый адаптер «Яндекс Маркета» регистрируется, и его продажа попадает в отчёт с себестоимостью по FIFO.

## 5. Подключение новых модулей без переработки основы

- **Ядро стабильно:** справочники + факты + FIFO-леджер. Модули добавляют свои таблицы с FK на ядро и не меняют существующие таблицы. Примеры:
  - закупки: `suppliers`, `purchase_orders` → при приёмке создают `purchases`;
  - склад: `warehouses`, `stock_movements` → `purchases.warehouse_id`;
  - налоги: `tax_rules` + отдельный расчёт поверх P&L.
- **Расширяемые справочники вместо новых колонок.** Тип расхода — значение `expense_type`. Хранение, штрафы, подписки добавляются без миграции структуры.
- **Новые источники данных подключаются через контракты, а не правкой ядра.** Новая площадка — это класс-адаптер в реестре (см. раздел 4). Так же можно сделать загрузку закупок из 1С или Excel: свой адаптер переводит данные в единый формат поступлений.
- **Единая точка записи фактов** (сервисный слой `app/services/`: ручные операции и синхронизация). Любой новый источник проходит через тот же пересчёт FIFO и не может обойти бизнес-правила.
- **События изменений.** Леджер пересчитывает товар → публикуется событие `product_changed(product_id, from_date)`. На него подписываются витрины, кэш отчётов, уведомления и ИИ-агенты. В прототипе пересчёт синхронный; в продакшене — outbox-таблица и очередь.
- **Отчёты — SQL поверх ядра**, в отдельном файле. Новый отчёт — новый запрос, а не изменение схемы.
- **ИИ-агенты** получают доступ через то же REST API (или MCP-обёртку над ним) только на чтение. Пример: «почему упала маржа WB?» → агент вызывает `/api/breakdown/profit` и объясняет по операциям.

## Обоснование технических решений

| Решение | Почему |
|---|---|
| Python + FastAPI | Быстрая разработка, валидация входных данных через Pydantic, автодокументация API на `/docs` |
| SQLite (прототип) → PostgreSQL (прод) | Разрешено заданием, ноль настройки. Схема переносится 1:1 (`INTEGER PRIMARY KEY` → `bigserial`, `TEXT` даты → `date`) |
| Сырой SQL (`sqlite3`) вместо SQLAlchemy | См. раздел ниже |
| FIFO как чистая функция в Python, а не в SQL | Логика с возвратами и пересортировкой событий читается и тестируется в Python гораздо проще; SQL используется для агрегации |
| Хранение результата FIFO в таблице | Отчёты становятся простыми агрегатами и работают быстро; при этом аллокации всегда можно пересобрать из фактов |
| Деньги в копейках | Нет ошибок округления |
| Vanilla JS + Chart.js | Нет сборки фронтенда: прототип запускается одной командой |

### Почему сырой SQL, а не SQLAlchemy

**Причины для прототипа:**
1. **Задание просит приложить SQL-запрос, используемый для отчётности.** `db/reports.sql` и есть этот запрос: приложение читает его из файла и выполняет как есть. Проверяющий видит ровно тот SQL, по которому считается отчёт, а не сгенерированный ORM или отдельную «демонстрационную» копию, которая может разойтись с кодом.
2. **Отчёты — аналитические запросы.** CTE, `UNION`, условная агрегация через `CASE`, `COALESCE` поверх нескольких `LEFT JOIN`. ORM их не упрощает: на SQLAlchemy Core тот же запрос длиннее и хуже читается. Сырой SQL можно открыть в DBeaver, проверить через `EXPLAIN` и сверить с финансистом.
3. **Бизнес-логика не живёт в БД.** FIFO — чистая функция над dataclass-ами (`app/domain/fifo.py`). Слой доступа к данным тонкий: несколько простых `INSERT`/`SELECT`, объектная модель ORM почти ничего не добавляет.
4. **Минимум зависимостей и настройки** при ограничении по времени: `sqlite3` встроен в Python.

**Осознанные минусы:**
- нет миграций: схема создаётся через `CREATE TABLE IF NOT EXISTS`, изменить существующую таблицу нельзя;
- в паре мест используются функции диалекта SQLite (`datetime('now')`, `strftime`), при переходе на PostgreSQL их нужно поправить;
- в CRUD-местах есть повторяющийся код: ручные `INSERT` с перечислением колонок, маппинг строк;
- нет проверки типов между кодом и схемой: опечатку в имени колонки ловят только тесты.

**В продакшене — гибрид:**
- **SQLAlchemy + Alembic** для схемы, миграций и записи фактов: поступления, продажи, возвраты, расходы, интеграции. Там полезны модели, транзакции, upsert и типизация.
- **Аналитические запросы остаются SQL**: в файлах, во view или в материализованных витринах. Выполняются через `session.execute(text(...))`. Их проще читать, оптимизировать и согласовывать с финансами.
