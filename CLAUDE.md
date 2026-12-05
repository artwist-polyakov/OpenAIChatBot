# OpenAI ChatBot - Claude Instructions

## Боевой сервер

Эти факты нужны, чтобы не подключаться не туда и не искать промпт в репозитории.

- Хост бота: `46.149.74.93` (`v2200429.hosted-by-vdsina.ru`), каталог `/root/OpenAIChatBot`, контейнер `JaecooJ8Bot`, Telegram `@JaecooJ8_guide_bot`.
- SSH только через `.cursor/skills/ssh-remote-connection`. Скилл `ssh-remote-connection-new` ведёт на другую машину, `195.2.78.87`. Для этого бота его не использовать.
- Не читать и не писать `.env`. В логах не выводить строки `getUpdates`: в URL есть токен бота.
- Код на сервере обновлять только по явной просьбе. Смена модели и промпта — это правка `data/openai_request.json` и `docker compose restart bot`. Образ пересобирать не нужно: конфиг читается с тома при старте процесса.
- Промпт, модель и tools в git не лежат. Каталог `data/` в `.gitignore`. Сейчас в `data/openai_request.json`: модель `gpt-6.1-terra`, `reasoning.effort` = `medium`, инструмент `file_search`, vector store `vs_kFoYvvAfsHNCZu6Tq9KfFiVY` (Jaecoo Vector Store). Файлы базы: руководство по эксплуатации, гарантия, голосовые команды, `links.txt`.
- Бот консультирует по автомобилю Jaecoo J8 и отвечает только по найденным фрагментам базы. Несколько вариантов перечисляет отдельно. Если сведений нет или они противоречат друг другу, говорит об этом и рекомендует официального дилера.
- Сохранённые промпты отключены с 30 ноября 2026 года. `PROMPT_ID` не использовать. Текст старого промпта в логах и через `/v1/prompts` не восстановить: endpoint отвечает 404.
- На сервере `src/bot.py` отличается от `main` незакоммиченной правкой: удалён `profiles_sample_rate`. В `sentry-sdk` 3 этой опции нет, чистая сборка с `main` падает на старте. Эту строку не возвращать, пока правка не влита.


## Project Overview

Telegram бот с интеграцией OpenAI Responses API. Продолжает историю через
`previous_response_id`; инструкции и настройки запроса загружает из локального JSON.

**Tech Stack:**
- Python 3.12
- python-telegram-bot 21.x (async)
- openai 2.14.0+ (Responses API)
- Sentry для мониторинга
- Docker для deployment

## Architecture

### Слои приложения

```
bot.py                    # Точка входа, инициализация, graceful shutdown
├── handlers.py           # Обработка сообщений и команд
│   ├── conversation_manager.py  # Локальные ссылки на последние Responses
│   ├── access_control.py        # Rate limiting, whitelist/blacklist
│   └── chat_manager.py          # Персистентность данных о чатах
└── config.py             # Загрузка переменных окружения и пути конфигурации запроса
```

### Поток обработки сообщения

1. Валидация сообщения (`handlers.py`)
2. Проверка доступа (`access_control.py`)
3. Rate limiting (`access_control.py`)
4. Получение `previous_response_id` (`conversation_manager.py`)
5. Вызов Responses API с локальной конфигурацией и обновление ID (`handlers.py`)
6. Очистка ответа (`utils.py`)
7. Отправка ответа пользователю

### Управление историей Responses

- ID последних ответов хранятся в памяти с heap-структурой для срока жизни
- Ключ: `(chat_id, user_id)` — уникальный для каждого пользователя в каждом чате
- Автоочистка через `CONVERSATION_LIFETIME_HOURS` (по умолчанию 24 часа)
- Фоновая задача `cleanup_old_conversations()` запускается каждый час
- `/reset` сбрасывает локальную ссылку на историю, не удаляя ответы из OpenAI
- Перезапуск процесса очищает локальные ссылки на историю

## Development Commands

### Docker
```bash
docker-compose up -d        # Запуск
docker-compose logs -f      # Логи
docker-compose down         # Остановка
docker-compose build        # Пересборка
```

### Локальная разработка
```bash
# Из корня репозитория
pip install -r src/requirements.txt
python src/bot.py
```

### Проверка синтаксиса
```bash
python -m py_compile src/*.py
```

### Проверки миграции API
```bash
python -m unittest discover -s tests -v
```

### Линтинг
```bash
python -m flake8 src/
python -m isort src/ --check-only
```

## Key Files

| Файл | Назначение |
|------|-----------|
| `src/conversation_manager.py` | Хранение последнего response ID для каждого чата и пользователя |
| `src/handlers.py` | Обработка сообщений, вызов Responses API |
| `src/access_control.py` | Rate limiting, whitelist/blacklist, file lock |
| `src/config.py` | Загрузка env переменных |
| `src/response_config.py` | Проверка JSON и сборка параметров Responses API |
| `src/bot.py` | Точка входа, graceful shutdown |
| `examples/openai_request.example.json` | Шаблон локальной конфигурации запроса |
| `docs/MIGRATION_GUIDE.md` | Перенос инструкций и настроек с сохранённых промптов |

## OpenAI Integration

### Responses API

```python
from response_config import build_response_params

# config — проверенная конфигурация, загруженная при запуске.
params = build_response_params(config, message, previous_response_id)
response = await client.responses.create(**params)
```

### Конфигурация запроса

- `OPENAI_REQUEST_CONFIG_FILE` по умолчанию указывает на `data/openai_request.json`
  относительно рабочей директории процесса.
- `model` и `instructions` — обязательные непустые строки. Шаблон содержит пустые
  значения, чтобы оператор явно перенёс реальную конфигурацию.
- Необязательный `input` содержит начальные сообщения с сохранёнными ролями и
  добавляется только при новом диалоге или после сброса.
- `instructions`, `tools` и настройки модели передаются при каждом запросе:
  `previous_response_id` не переносит верхнеуровневые инструкции.
- Конфигурация кешируется при запуске; после изменения файла требуется перезапуск.
- `store` всегда `true`; `stream` и `background` можно опустить или задать `false`.
- `prompt`, `previous_response_id`, `conversation`, `extra_body`, `extra_headers`
  и `extra_query` в файле конфигурации запрещены.
- Остальные поля ограничены списком в `src/response_config.py`;
  неизвестные параметры отклоняются.
- В Docker используется существующий том `./data:/app/data`.

## Code Style

- Max line length: 99
- Complexity: 10
- Formatter: black, isort
- Linter: flake8

## Important Notes

- Не читать/писать `.env` файлы
- Responses API возвращает ответ синхронно (без polling)
- Сохранённые промпты и `/v1/prompts` отключены 30 ноября 2026 года; `PROMPT_ID`
  больше не используется. Точный прежний текст нельзя восстановить по одному ID.
- Conversations API в этом проекте не используется; история связана через
  `previous_response_id`.
