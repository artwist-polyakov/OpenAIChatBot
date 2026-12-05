# OpenAI ChatBot

Telegram-бот с интеграцией OpenAI Responses API. Инструкции, модель и инструменты
задаются в локальном JSON-файле; история продолжается через `previous_response_id`.

> **Миграция обязательна для прежних установок:** OpenAI отключила сохранённые
> промпты 30 ноября 2026 года. `PROMPT_ID` больше не используется. Перед запуском
> перенесите прежний текст и настройки в JSON по [гайду миграции](docs/MIGRATION_GUIDE.md).
> Обновления кода без этого файла недостаточно.

## Требования

- Python 3.12+
- Docker и Docker Compose (для production)
- OpenAI API ключ
- Telegram Bot Token

## Быстрый старт

### 1. Клонирование и настройка

```bash
git clone <repo-url>
cd OpenAIChatBot

# Копируем настройки окружения и шаблон запроса
cp .env.example .env
mkdir -p data
cp examples/openai_request.example.json data/openai_request.json
```

### 2. Настройка .env

```bash
# Telegram
BOT_TOKEN=your_telegram_bot_token

# OpenAI
OPENAI_API_KEY=your_openai_api_key
OPENAI_REQUEST_CONFIG_FILE=data/openai_request.json
```

### 3. Настройка запроса OpenAI

Откройте `data/openai_request.json` и заполните `model` и `instructions` реальными
значениями. Они намеренно пустые в шаблоне: неизменённая копия не должна запустить
бота с произвольной моделью или утраченными инструкциями.

Перенесите инструменты, идентификаторы хранилищ файлов и настройки генерации из
прежней конфигурации. Для базы знаний задайте `file_search` и `vector_store_ids`
в `tools`; одного текста инструкции для подключения файлов недостаточно.
Если использовались начальные сообщения или примеры ответов, сохраните их роли
в необязательном списке `input`. Он добавляется только в начале нового диалога.

Путь отсчитывается от рабочей директории процесса. В Docker стандартный файл
доступен как `/app/data/openai_request.json` через уже существующий том
`./data:/app/data`. **После изменения JSON перезапустите бот:** настройки загружаются
при запуске. Подробности и ограничения — в [гайде миграции](docs/MIGRATION_GUIDE.md).

### 4. Запуск

**Docker (рекомендуется):**
```bash
docker compose up -d --build
```

**Локально:**
```bash
# Из корня репозитория
pip install -r src/requirements.txt
python src/bot.py
```

Для локального запуска процессу также нужен доступ на запись к `/app/data`:
существующий файл блокировки задан как `/app/data/bot.lock` в `src/config.py`.

### 5. Проверки

```bash
python -m unittest discover -s tests -v
```

Автоматические проверки перехватывают HTTP-запросы настоящего SDK и не подтверждают наличие
доступа к выбранной модели или корректность перенесённой базы знаний. После запуска
проверьте ответ на сообщение, продолжение диалога, `/reset` и вопрос по своим файлам.

## Команды бота

- `/reset` — Сбросить историю диалога
- `/chatinfo` — Информация о текущем чате

## Структура проекта

```
OpenAIChatBot/
├── src/
│   ├── bot.py                    # Точка входа
│   ├── config.py                 # Конфигурация
│   ├── response_config.py        # Проверка JSON и сборка запроса OpenAI
│   ├── handlers.py               # Обработчики сообщений
│   ├── conversation_manager.py   # ID ответов для продолжения диалога
│   ├── access_control.py         # Rate limiting, доступ
│   ├── chat_manager.py           # Персистентность чатов
│   ├── utils.py                  # Утилиты
│   ├── requirements.txt
│   └── Dockerfile
├── data/                         # Локальные настройки запроса и данные чатов
├── examples/
│   └── openai_request.example.json
├── logs/                         # Логи
├── docs/
│   └── MIGRATION_GUIDE.md        # Гайд по миграции
├── docker-compose.yml
├── .env.example
└── README.md
```

## Конфигурация

| Переменная | Описание | По умолчанию |
|------------|----------|--------------|
| `BOT_TOKEN` | Telegram Bot Token | - |
| `OPENAI_API_KEY` | OpenAI API ключ | - |
| `OPENAI_REQUEST_CONFIG_FILE` | Путь к JSON с моделью, инструкциями и настройками запроса | `data/openai_request.json` |
| `USERS` | Whitelist usernames или `*` | `*` |
| `ALLOWED_CHATS` | Whitelist chat_id или `*` | `*` |
| `RATE_LIMIT_MESSAGES` | Макс сообщений в окне | `10` |
| `RATE_LIMIT_WINDOW` | Временное окно (сек) | `60` |
| `CONVERSATION_LIFETIME_HOURS` | Срок хранения локальной ссылки на последний ответ, часы | `24` |

`store=true` устанавливается для продолжения истории. Поля `prompt`,
`previous_response_id`, `conversation`, `extra_body`, `extra_headers` и `extra_query`
в JSON запрещены; `stream` и `background` допускаются только со значением `false`.
Остальные допустимые поля перечислены в [гайде миграции](docs/MIGRATION_GUIDE.md);
неизвестные поля отклоняются. Параметры должны поддерживаться выбранной моделью.

## Мониторинг (Sentry)

Для включения мониторинга добавьте в `.env`:

```bash
SENTRY_DSN=https://xxx@sentry.io/xxx
SENTRY_ENVIRONMENT=production
```

## Документация

- [Миграция с сохранённых промптов и Assistants API](docs/MIGRATION_GUIDE.md)
- [Официальная миграция с объектов промптов](https://developers.openai.com/api/docs/guides/prompting/migrate-from-prompt-object)
- [OpenAI Responses API](https://developers.openai.com/api/reference/python/resources/responses/methods/create)

## Лицензия

MIT
