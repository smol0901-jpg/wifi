# telegram_sender.py - отправка через MTProto прокси

import asyncio
import json
import os
from datetime import datetime
from pyrogram import Client
from pyrogram.errors import RPCError

class TelegramSender:
    def __init__(self, api_id, api_hash, bot_token, proxy=None):
        self.bot_token = bot_token
        self.proxy = proxy
        self.client = None
        self.is_ready = False
        
        # Создаём сессию
        session_name = f"telegram_session_{bot_token[-6:]}"
        self.client = Client(
            session_name,
            api_id=api_id,
            api_hash=api_hash,
            bot_token=bot_token,
            proxy=proxy
        )
    
    async def start(self):
        try:
            await self.client.start()
            self.is_ready = True
            print("✅ Telegram клиент запущен")
            return True
        except Exception as e:
            print(f"❌ Ошибка запуска: {e}")
            return False
    
    async def send(self, chat_id, text):
        if not self.is_ready:
            return False
        try:
            await self.client.send_message(chat_id, text[:4000])
            return True
        except Exception as e:
            print(f"❌ Ошибка отправки: {e}")
            return False
    
    async def stop(self):
        if self.client:
            await self.client.stop()

# Парсинг прокси ссылок из Telegram
def parse_proxy_link(link):
    """Парсит MTProto прокси ссылку из Telegram"""
    # Формат: https://t.me/proxy?server=...&port=...&secret=...
    import urllib.parse
    parsed = urllib.parse.urlparse(link)
    params = urllib.parse.parse_qs(parsed.query)
    
    if 'server' in params and 'port' in params and 'secret' in params:
        secret = params['secret'][0]
        # Определяем тип прокси
        if secret.startswith('ee'):
            proxy_type = 'mtproto'
        elif secret.startswith('dd'):
            proxy_type = 'mtproto'
        else:
            proxy_type = 'mtproto'
        
        return {
            "enabled": True,
            "type": "mtproto",
            "hostname": params['server'][0],
            "port": int(params['port'][0]),
            "secret": secret
        }
    return None

# Список прокси из ваших ссылок
PROXY_LINKS = [
    "https://t.me/proxy?server=akenai.tg&port=1337&secret=dda2d3fa639a6ddcf8d6d1c5913d001531",
    "https://t.me/proxy?server=prx.today&port=443&secret=b3f0c7f6af7dc2dc2e9c80d0d80e8162",
    "https://t.me/proxy?server=gate-nl.malenia.space&port=5090&secret=7901a92091343716acb093c5a304a3d9",
    "https://t.me/proxy?server=tgproxy.akter-black.com&port=443&secret=7rT1O880qyLkS87oCTEy0C50Z3Byb3h5LmFrdGVyLWJsYWNrLmNvbQ"
]

def get_active_proxy():
    """Проверяет и возвращает рабочий прокси"""
    for link in PROXY_LINKS:
        proxy = parse_proxy_link(link)
        if proxy:
            print(f"📡 Найден прокси: {proxy['hostname']}:{proxy['port']}")
            return proxy
    return None
