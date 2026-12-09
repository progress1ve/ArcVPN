"""
Точка входа VPN Telegram бота.

Инициализирует бота, диспетчер, применяет миграции и запускает polling.
"""
import asyncio
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import sys
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN
from database.migrations import run_migrations
from database.db_settings import get_trial_days, is_trial_enabled

from bot.services.vpn_api import close_all_clients
from bot.services.broadcast_worker import run_broadcast_worker
from bot.services.admin_broadcast_worker import run_admin_broadcast_worker
from bot.services.scheduler import (
    run_daily_tasks,
    run_update_check_scheduler,
    run_traffic_sync_scheduler,
    run_yookassa_reconciliation_scheduler,
    run_recurring_payment_scheduler,
    run_lifecycle_scheduler,
    run_fleet_alert_scheduler,
)

# Импорт роутеров
from bot.handlers.user import router as user_router
from bot.handlers.admin import admin_router


# Создаём папку для логов если её нет (важно сделать до basicConfig)
os.makedirs("logs", exist_ok=True)


# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s] - %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            "logs/bot.log", 
            maxBytes=1024 * 1024,  # 1 мегабайт
            backupCount=3, 
            encoding="utf-8"
        )
    ]
)

# Уменьшаем шум от aiohttp
logging.getLogger("aiohttp").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)





async def on_startup(bot: Bot):
    """Действия при запуске бота."""
    logger.info("🚀 Бот запускается...")
    
    # Применяем миграции БД
    run_migrations()
    
    # Информация о боте
    bot_info = await bot.get_me()
    bot.my_username = bot_info.username
    logger.info(f"✅ Бот запущен: @{bot_info.username}")

    try:
        await bot.set_my_short_description(
            short_description="ArcVPN — быстрый VPN, который просто работает."
        )
        await bot.set_my_description(description=(
            "🛡 ArcVPN — быстрый и надёжный VPN без лишних сложностей.\n\n"
            "⚡ Стабильные серверы для видео, мессенджеров и сайтов.\n"
            "🔥 Российские сервисы продолжают работать с VPN.\n"
            "📱 Кабинет подскажет, как подключить ваше устройство."
            + (f"\n🎁 Бесплатный триал для новых пользователей — {get_trial_days()} дн."
               if is_trial_enabled() else "")
        ))
        logger.info("✅ Описание профиля бота обновлено")
    except Exception as exc:
        logger.warning("⚠️ Не удалось обновить описание профиля бота: %s", exc)

    # Кнопка-меню чата открывает Mini App (Svelte SPA на subscription-сервисе).
    # Public cabinet can live on a dedicated apex domain while stable
    # subscription URLs remain on SUBSCRIPTION_URL.
    try:
        from aiogram.types import MenuButtonWebApp, WebAppInfo
        from config import SUBSCRIPTION_URL
        cabinet_base_url = os.getenv("WEBAPP_URL", SUBSCRIPTION_URL).rstrip("/")
        webapp_url = f"{cabinet_base_url}/app"
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Открыть", web_app=WebAppInfo(url=webapp_url))
        )
        logger.info(f"✅ Кнопка Mini App установлена: {webapp_url}")
    except Exception as exc:
        logger.warning(f"⚠️ Не удалось установить кнопку Mini App: {exc}")


async def on_shutdown(bot: Bot):
    """Действия при остановке бота."""
    logger.info("🛑 Бот останавливается...")
    
    # Закрываем все VPN API сессии
    await close_all_clients()
    
    logger.info("✅ Бот остановлен")


async def main():
    """Главная функция запуска бота."""
    # Импортируем кастомную сессию с fallback для ошибок Markdown
    from bot.middlewares.parse_mode_fallback import SafeParseSession
    
    # Создаём бота с кастомной сессией и диспетчер
    session = SafeParseSession()
    bot = Bot(token=BOT_TOKEN, session=session)
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)
    
    # Регистрируем middleware для актуальной версии пользовательского соглашения
    from bot.middlewares.subscription_check import SubscriptionCheckMiddleware
    from bot.middlewares.debug_logging import DebugLoggingMiddleware
    
    # Сначала debug middleware (чтобы логировать ВСЕ события)
    dp.callback_query.middleware(DebugLoggingMiddleware())
    
    # Потом legal consent gate
    dp.message.middleware(SubscriptionCheckMiddleware())
    dp.callback_query.middleware(SubscriptionCheckMiddleware())
    
    # Регистрируем роутеры
    # Порядок важен: сначала более специфичные, потом общие
    dp.include_router(admin_router)           # Админ-панель (общая)
    dp.include_router(user_router)            # Пользователь (имеет строгий внутренний порядок)
    
    # Глобальный обработчик ошибок сети
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.types import ErrorEvent
    
    @dp.errors()
    async def global_error_handler(event: ErrorEvent):
        """Перехватывает сетевые ошибки Telegram API и пишет короткий warning."""
        exception = event.exception
        if isinstance(exception, TelegramNetworkError):
            logger.warning(f"⚠️ Нет связи с Telegram API: {exception}")
            return True  # Ошибка обработана, не пробрасываем дальше
        # Остальные ошибки логируем как обычно
        logger.error(f"Необработанная ошибка: {exception}", exc_info=True)
        return True
    
    # Регистрируем startup/shutdown
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    
    # Удаляем старые обновления и запускаем polling
    await bot.delete_webhook(drop_pending_updates=True)
    

    
    # Запускаем планировщик ежедневных задач (статистика + бэкапы)
    daily_tasks = asyncio.create_task(run_daily_tasks(bot))
    # Запускаем планировщик проверки обновлений
    update_tasks = asyncio.create_task(run_update_check_scheduler(bot))
    # Запускаем планировщик синхронизации трафика (каждые 5 мин)
    traffic_tasks = asyncio.create_task(run_traffic_sync_scheduler(bot))
    payment_reconciliation_tasks = asyncio.create_task(
        run_yookassa_reconciliation_scheduler(bot)
    )
    recurring_payment_tasks = asyncio.create_task(run_recurring_payment_scheduler(bot))
    lifecycle_tasks = asyncio.create_task(run_lifecycle_scheduler(bot))
    broadcast_tasks = asyncio.create_task(run_broadcast_worker(bot))
    admin_broadcast_tasks = asyncio.create_task(run_admin_broadcast_worker(bot))
    fleet_alert_tasks = asyncio.create_task(run_fleet_alert_scheduler(bot))
    from bot.services.hostup_bandwidth import run_hostup_bandwidth_monitor
    hostup_tasks = asyncio.create_task(run_hostup_bandwidth_monitor(bot))
    from bot.services.friend_subscriptions import run_friend_cleanup
    friend_cleanup_tasks = asyncio.create_task(run_friend_cleanup())
    
    try:
        await dp.start_polling(bot)
    finally:
        daily_tasks.cancel()
        update_tasks.cancel()
        traffic_tasks.cancel()
        payment_reconciliation_tasks.cancel()
        recurring_payment_tasks.cancel()
        lifecycle_tasks.cancel()
        broadcast_tasks.cancel()
        admin_broadcast_tasks.cancel()
        fleet_alert_tasks.cancel()
        hostup_tasks.cancel()
        friend_cleanup_tasks.cancel()
        await bot.session.close()


if __name__ == "__main__":
    # Запускаем бота
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Получен сигнал остановки")
