# NEURAL_ARCHITECT Modules
# Импорт всех модулей для удобства

from .smart_monitor import SmartMonitor
from .speed_priority import SpeedBasedPriority
from .web_dashboard import start_web_server
from .telegram_bot import TelegramBot
from .auto_updater import AutoUpdater

__all__ = [
    'SmartMonitor',
    'SpeedBasedPriority', 
    'start_web_server',
    'TelegramBot',
    'AutoUpdater'
]
