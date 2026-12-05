"""Telegram бот с интеграцией OpenAI Responses API."""
import logging
import signal
import sys

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    JobQueue,
    MessageHandler,
    filters,
)

from access_control import acquire_lock, release_lock, set_bot_info
from config import (
    BOT_TOKEN,
    OPENAI_REQUEST_CONFIG_FILE,
    SENTRY_DSN,
    SENTRY_ENVIRONMENT,
    SENTRY_PROFILES_SAMPLE_RATE,
    SENTRY_TRACES_SAMPLE_RATE,
)
from conversation_manager import cleanup_old_conversations, clear_all_conversations
from handlers import chat_manager, get_chat_info, handle_message, reset_conversation
from response_config import load_response_config
from utils import is_blocked_by_user, setup_logging

# Настройка логирования
setup_logging()


def sentry_before_send(event, hint):
    """Фильтрация ожидаемых ошибок Telegram из Sentry."""
    if "exc_info" in hint:
        exc_type, exc, _ = hint["exc_info"]
        if exc_type and "NetworkError" in exc_type.__name__:
            return None
        if exc is not None and is_blocked_by_user(exc):
            return None

    log_record = hint.get("log_record")
    if log_record is not None and is_blocked_by_user(log_record.getMessage()):
        return None

    return event


# Инициализация Sentry
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
        profiles_sample_rate=SENTRY_PROFILES_SAMPLE_RATE,
        integrations=[
            LoggingIntegration(
                level=logging.INFO,
                event_level=logging.ERROR,
            ),
        ],
        environment=SENTRY_ENVIRONMENT,
        before_send=sentry_before_send,
    )
    logging.info("Sentry monitoring initialized")


async def init_bot(application: Application):
    """Инициализация бота и получение информации о нем."""
    bot_info = await application.bot.get_me()
    set_bot_info(bot_info)
    logging.info(f"Bot initialized: @{bot_info.username}")


async def startup(application: Application):
    """Действия при запуске бота."""
    await init_bot(application)
    logging.info("Очистка локального кэша conversations при запуске...")
    clear_all_conversations()


def graceful_shutdown(signum, frame):
    """Обработчик сигналов для graceful shutdown."""
    sig_name = signal.Signals(signum).name
    logging.info(f"Received signal {sig_name}, initiating graceful shutdown...")

    try:
        chat_manager._save_chats()
        logging.info("Chat data saved successfully")
    except Exception as e:
        logging.error(f"Error saving chat data: {e}")

    release_lock()
    logging.info("Graceful shutdown completed")
    sys.exit(0)


def main():
    """Точка входа в приложение."""
    # Проверяем конфигурацию до блокировки и запуска обработки сообщений.
    load_response_config(OPENAI_REQUEST_CONFIG_FILE)

    # Получаем блокировку
    acquire_lock()

    # Устанавливаем обработчики сигналов
    signal.signal(signal.SIGTERM, graceful_shutdown)
    signal.signal(signal.SIGINT, graceful_shutdown)

    try:
        application = (
            ApplicationBuilder()
            .token(BOT_TOKEN)
            .job_queue(JobQueue())
            .post_init(startup)
            .connect_timeout(30.0)
            .read_timeout(30.0)
            .write_timeout(30.0)
            .build()
        )

        # Регистрация обработчиков
        application.add_handler(CommandHandler("chatinfo", get_chat_info))
        application.add_handler(CommandHandler("reset", reset_conversation))
        application.add_handler(
            MessageHandler(filters.TEXT & (~filters.COMMAND), handle_message)
        )

        # Фоновая задача очистки conversations
        async def cleanup_job(context: ContextTypes.DEFAULT_TYPE):
            await cleanup_old_conversations()

        application.job_queue.run_repeating(cleanup_job, interval=3600)

        # Запуск бота
        application.run_polling()
    finally:
        release_lock()


if __name__ == "__main__":
    main()
