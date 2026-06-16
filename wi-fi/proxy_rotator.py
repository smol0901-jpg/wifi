# proxy_rotator.py - автоматический выбор и ротация прокси

import requests
import time
import random
import threading
from datetime import datetime

class ProxyRotator:
    def __init__(self, bot_token, chat_id):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.current_proxy = None
        self.proxy_list = []
        self.working_proxy = None
        self.last_check = 0
        self.check_interval = 300  # Проверять каждые 5 минут
        
        # Ваши MTProto прокси конвертируем в SOCKS5
        self.init_proxy_list()
    
    def init_proxy_list(self):
        """Инициализация списка прокси из ваших ссылок"""
        # Конвертируем MTProto ссылки в SOCKS5 адреса
        self.proxy_list = [
            # SOCKS5 прокси (если есть)
            {"type": "socks5", "host": "127.0.0.1", "port": 1080},
            {"type": "socks5", "host": "127.0.0.1", "port": 9050},
            {"type": "socks5", "host": "127.0.0.1", "port": 9150},
            
            # HTTP прокси из ваших ссылок (IP адреса)
            {"type": "http", "host": "173.249.36.34", "port": 443},
            {"type": "http", "host": "89.117.63.176", "port": 443},
            {"type": "http", "host": "89.117.60.143", "port": 443},
            {"type": "http", "host": "77.233.214.222", "port": 443},
            {"type": "http", "host": "83.147.216.163", "port": 443},
            {"type": "http", "host": "89.117.56.77", "port": 443},
            {"type": "http", "host": "89.117.61.184", "port": 443},
            {"type": "http", "host": "89.117.60.193", "port": 443},
            {"type": "http", "host": "89.117.60.213", "port": 443},
            {"type": "http", "host": "89.117.61.69", "port": 443},
            {"type": "http", "host": "82.208.20.149", "port": 443},
            {"type": "http", "host": "78.47.67.183", "port": 8443},
            {"type": "http", "host": "5.75.218.189", "port": 8443},
            {"type": "http", "host": "213.226.124.186", "port": 443},
            {"type": "http", "host": "194.50.94.154", "port": 993},
            {"type": "http", "host": "91.108.239.189", "port": 993},
            {"type": "http", "host": "91.108.248.222", "port": 443},
            {"type": "http", "host": "91.108.248.191", "port": 443},
            {"type": "http", "host": "94.125.102.217", "port": 443},
            {"type": "http", "host": "178.105.168.17", "port": 443},
            {"type": "http", "host": "72.56.41.35", "port": 443},
            {"type": "http", "host": "31.56.229.49", "port": 443},
            {"type": "http", "host": "176.125.240.195", "port": 443},
            {"type": "http", "host": "2.26.99.245", "port": 8443},
            {"type": "http", "host": "186.246.16.232", "port": 443},
            {"type": "http", "host": "79.137.196.223", "port": 5443},
            {"type": "http", "host": "195.133.20.10", "port": 443},
        ]
    
    def test_proxy(self, proxy):
        """Проверяет работает ли прокси с Telegram API"""
        try:
            proxy_url = f"{proxy['type']}://{proxy['host']}:{proxy['port']}"
            proxies = {"http": proxy_url, "https": proxy_url}
            
            url = f"https://api.telegram.org/bot{self.bot_token}/getMe"
            response = requests.get(url, proxies=proxies, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('ok'):
                    return True
            return False
        except Exception as e:
            return False
    
    def find_working_proxy(self):
        """Находит первый работающий прокси"""
        print("🔍 Поиск работающего прокси...")
        
        # Сначала пробуем без прокси
        try:
            url = f"https://api.telegram.org/bot{self.bot_token}/getMe"
            response = requests.get(url, timeout=10)
            if response.status_code == 200 and response.json().get('ok'):
                print("✅ Прямое подключение работает (прокси не нужен)")
                self.working_proxy = None
                return None
        except:
            pass
        
        # Пробуем прокси из списка
        for proxy in self.proxy_list:
            if self.test_proxy(proxy):
                print(f"✅ Найден рабочий прокси: {proxy['type']}://{proxy['host']}:{proxy['port']}")
                self.working_proxy = proxy
                return proxy
        
        print("⚠️ Работающий прокси не найден")
        return None
    
    def get_proxy(self):
        """Возвращает текущий рабочий прокси, при необходимости обновляет"""
        now = time.time()
        
        # Проверяем раз в 5 минут
        if now - self.last_check > self.check_interval:
            self.last_check = now
            self.find_working_proxy()
        
        if self.working_proxy:
            return {
                "http": f"{self.working_proxy['type']}://{self.working_proxy['host']}:{self.working_proxy['port']}",
                "https": f"{self.working_proxy['type']}://{self.working_proxy['host']}:{self.working_proxy['port']}"
            }
        return None
    
    def send_message(self, text):
        """Отправляет сообщение через Telegram с авто-прокси"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        data = {"chat_id": self.chat_id, "text": text[:4000]}
        
        # Пробуем без прокси
        try:
            response = requests.post(url, json=data, timeout=15)
            if response.status_code == 200:
                return True
        except:
            pass
        
        # Пробуем с прокси
        proxy = self.get_proxy()
        if proxy:
            try:
                response = requests.post(url, json=data, proxies=proxy, timeout=15)
                if response.status_code == 200:
                    return True
            except:
                pass
        
        return False

# Глобальный экземпляр
proxy_rotator = None

def init_proxy_rotator(bot_token, chat_id):
    global proxy_rotator
    proxy_rotator = ProxyRotator(bot_token, chat_id)
    return proxy_rotator

def send_with_proxy(text):
    """Отправка сообщения с автоматическим выбором прокси"""
    if proxy_rotator:
        return proxy_rotator.send_message(text)
    return False
