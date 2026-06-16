import os
import sys
import subprocess
import re
import time
import requests
import sqlite3
import json
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from datetime import datetime
import socket
import winreg
from collections import deque
import logging
from logging.handlers import RotatingFileHandler

# ========== КОНФИГУРАЦИЯ ==========
TELEGRAM_BOT_TOKEN = "6706048508:AAFTvnY6Z2dxQVFWb5w0XXVKRYLBEHrXWAM"
TELEGRAM_CHAT_ID = "-1003809082245"
LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
DB_PATH = os.path.join(os.path.dirname(__file__), "wifi_networks.db")
QUEUE_FILE = os.path.join(os.path.dirname(__file__), "message_queue.json")
STATS_DB = os.path.join(os.path.dirname(__file__), "statistics.db")

# Адаптивные интервалы (оптимизированные для малой памяти)
INTERVALS = [5, 15, 30, 60, 120, 300, 600]
INTERVAL_NAMES = ["5 сек", "15 сек", "30 сек", "1 мин", "2 мин", "5 мин", "10 мин"]
STABLE_TIME_REQUIRED = 180
SYNC_INTERVAL = 86400

# Ограничения для экономии памяти
MAX_LOG_LINES = 200
MAX_HISTORY_RECORDS = 100
CACHE_TIMEOUT = 2
# ================================

os.makedirs(LOG_DIR, exist_ok=True)
logger = logging.getLogger("NetworkWatcher")
logger.setLevel(logging.INFO)
handler = RotatingFileHandler(os.path.join(LOG_DIR, "network_watcher.log"), maxBytes=5*1024*1024, backupCount=2, encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)

# Кэш для减少 запросов к системе
_cache = {}
_cache_time = {}

def get_cached(key, func, timeout=2):
    """Получение данных с кэшем"""
    now = time.time()
    if key in _cache and (now - _cache_time.get(key, 0)) < timeout:
        return _cache[key]
    result = func()
    _cache[key] = result
    _cache_time[key] = now
    return result

def run_hidden(cmd, timeout=3):
    """Скрытое выполнение команд (максимально быстро)"""
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags = subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='cp866', timeout=timeout, startupinfo=startupinfo, creationflags=subprocess.CREATE_NO_WINDOW)
        return result.stdout
    except:
        return ""

# ========== БАЗА ДАННЫХ (ЛЁГКАЯ) ==========
class Database:
    def __init__(self):
        self.init_db()
    
    def init_db(self):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS wifi_networks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ssid TEXT UNIQUE,
                priority INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                fail_count INTEGER DEFAULT 0,
                is_enabled INTEGER DEFAULT 1
            )
        ''')
        conn.commit()
        conn.close()
        
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS switch_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                from_ssid TEXT,
                to_ssid TEXT,
                duration INTEGER,
                success INTEGER
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS conditions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                condition_type TEXT,
                operator TEXT,
                value REAL,
                action TEXT,
                enabled INTEGER DEFAULT 1,
                trigger_count INTEGER DEFAULT 0,
                icon TEXT
            )
        ''')
        conn.commit()
        conn.close()
        self.init_conditions()
    
    def init_conditions(self):
        """6 лёгких шаблонов"""
        templates = [
            ("🚨 Потеря интернета", "no_internet", ">", 60, "telegram", "🚨"),
            ("⚠️ Высокий пинг", "ping_ms", ">", 100, "telegram", "⚠️"),
            ("📡 Слабый сигнал", "signal_quality", "<", 30, "notify", "📡"),
            ("📦 Потеря пакетов", "packet_loss", ">", 10, "telegram", "📦"),
            ("🔥 Высокий CPU", "cpu_percent", ">", 80, "notify", "🔥"),
            ("❌ Нет сети", "no_network", ">", 30, "telegram", "❌")
        ]
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM conditions")
        if cursor.fetchone()[0] == 0:
            for name, ctype, op, val, action, icon in templates:
                cursor.execute('INSERT INTO conditions (name, condition_type, operator, value, action, icon) VALUES (?, ?, ?, ?, ?, ?)', (name, ctype, op, val, action, icon))
        conn.commit()
        conn.close()
    
    def get_networks(self):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('SELECT ssid, priority, success_count FROM wifi_networks ORDER BY priority DESC')
        result = cursor.fetchall()
        conn.close()
        return result
    
    def add_network(self, ssid, priority=0):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('INSERT OR IGNORE INTO wifi_networks (ssid, priority) VALUES (?, ?)', (ssid, priority))
        conn.commit()
        conn.close()
    
    def remove_network(self, ssid):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('DELETE FROM wifi_networks WHERE ssid = ?', (ssid,))
        conn.commit()
        conn.close()
    
    def update_priority(self, ssid, priority):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('UPDATE wifi_networks SET priority = ? WHERE ssid = ?', (priority, ssid))
        conn.commit()
        conn.close()
    
    def update_success(self, ssid, success=True):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        if success:
            cursor.execute('UPDATE wifi_networks SET success_count = success_count + 1 WHERE ssid = ?', (ssid,))
        else:
            cursor.execute('UPDATE wifi_networks SET fail_count = fail_count + 1 WHERE ssid = ?', (ssid,))
        conn.commit()
        conn.close()
    
    def sync_with_windows(self, windows_networks):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        added = 0
        for ssid in windows_networks:
            try:
                cursor.execute('INSERT OR IGNORE INTO wifi_networks (ssid) VALUES (?)', (ssid,))
                if cursor.rowcount > 0:
                    added += 1
            except:
                pass
        conn.commit()
        conn.close()
        return added
    
    def add_switch_history(self, from_ssid, to_ssid, duration, success):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('INSERT INTO switch_history (from_ssid, to_ssid, duration, success) VALUES (?, ?, ?, ?)', (from_ssid, to_ssid, duration, success))
        conn.commit()
        conn.close()
        logger.info(f"SWITCH: {from_ssid} -> {to_ssid} | {duration}с | Успех: {success}")
    
    def get_switch_history(self, limit=MAX_HISTORY_RECORDS):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('SELECT timestamp, from_ssid, to_ssid, duration, success FROM switch_history ORDER BY timestamp DESC LIMIT ?', (limit,))
        result = cursor.fetchall()
        conn.close()
        return result
    
    def get_conditions(self):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('SELECT id, name, condition_type, operator, value, action, enabled, trigger_count, icon FROM conditions')
        result = cursor.fetchall()
        conn.close()
        return result
    
    def add_condition(self, name, ctype, operator, value, action, icon="⚙️"):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('INSERT INTO conditions (name, condition_type, operator, value, action, icon) VALUES (?, ?, ?, ?, ?, ?)', (name, ctype, operator, value, action, icon))
        conn.commit()
        conn.close()
    
    def delete_condition(self, cond_id):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('DELETE FROM conditions WHERE id = ?', (cond_id,))
        conn.commit()
        conn.close()
    
    def toggle_condition(self, cond_id):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('UPDATE conditions SET enabled = NOT enabled WHERE id = ?', (cond_id,))
        conn.commit()
        conn.close()
    
    def record_trigger(self, cond_id):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('UPDATE conditions SET trigger_count = trigger_count + 1 WHERE id = ?', (cond_id,))
        conn.commit()
        conn.close()
    
    def get_stats(self):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM switch_history")
        total = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM switch_history WHERE success = 1")
        success = cursor.fetchone()[0]
        conn.close()
        return total, success

class MessageQueue:
    def __init__(self, queue_file):
        self.queue_file = queue_file
        self.queue = deque(maxlen=100)
        self.lock = threading.Lock()
        self.load()
    
    def load(self):
        try:
            if os.path.exists(self.queue_file):
                with open(self.queue_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.queue = deque(data.get('messages', []), maxlen=100)
        except:
            pass
    
    def save(self):
        try:
            with open(self.queue_file, 'w', encoding='utf-8') as f:
                json.dump({'messages': list(self.queue)}, f, ensure_ascii=False, indent=2)
        except:
            pass
    
    def add(self, message):
        with self.lock:
            timestamp = datetime.now().strftime("%H:%M:%S")
            self.queue.append(f"[{timestamp}] {message}")
            self.save()
            self.try_send()
    
    def try_send(self):
        if self.has_internet() and len(self.queue) > 0:
            self.send_all()
    
    def has_internet(self):
        try:
            requests.get("https://www.google.com", timeout=3)
            return True
        except:
            return False
    
    def send_all(self):
        messages = list(self.queue)
        if not messages:
            return 0
        combined = "📦 СОБЫТИЯ\n" + "\n".join(messages[-5:])
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
            requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": combined[:3000]}, timeout=5)
            self.queue.clear()
            self.save()
            return len(messages)
        except:
            return 0
    
    def size(self):
        return len(self.queue)

class NetworkManager:
    def __init__(self, db):
        self.db = db
        self.start_time = datetime.now()
        self.no_internet_start = None
    
    def get_windows_networks(self):
        def _get():
            output = run_hidden(["netsh", "wlan", "show", "profiles"])
            networks = []
            for line in output.split('\n'):
                if ':' in line and ('Все профили пользователей' in line or 'All User Profile' in line):
                    ssid = line.split(':')[-1].strip()
                    if ssid and ssid not in networks:
                        networks.append(ssid)
            return networks
        return get_cached('windows_networks', _get, 60)
    
    def get_current_wifi(self):
        def _get():
            output = run_hidden(["netsh", "wlan", "show", "interfaces"])
            for line in output.split('\n'):
                if 'SSID' in line and ':' in line:
                    ssid = line.split(':')[-1].strip()
                    if ssid:
                        return ssid
            return None
        return get_cached('current_wifi', _get, CACHE_TIMEOUT)
    
    def get_signal_quality(self):
        def _get():
            output = run_hidden(["netsh", "wlan", "show", "interfaces"])
            for line in output.split('\n'):
                if 'Signal' in line and ':' in line:
                    signal = line.split(':')[-1].strip().replace('%', '')
                    try:
                        return int(signal)
                    except:
                        pass
            return 0
        return get_cached('signal', _get, CACHE_TIMEOUT)
    
    def measure_packet_loss(self):
        try:
            result = run_hidden(["ping", "-n", "3", "8.8.8.8"])
            loss_match = re.search(r'Потеряно = (\d+)', result)
            if loss_match:
                lost = int(loss_match.group(1))
                return (lost / 3) * 100
            return 0
        except:
            return None
    
    def get_ping(self):
        try:
            result = run_hidden(["ping", "-n", "2", "8.8.8.8"])
            times = re.findall(r'время[=<]\s*(\d+)мс', result)
            if times:
                return sum(int(t) for t in times) // len(times)
            return 0
        except:
            return 0
    
    def has_internet(self):
        try:
            requests.get("https://www.google.com", timeout=3)
            if self.no_internet_start:
                self.no_internet_start = None
            return True
        except:
            if self.no_internet_start is None:
                self.no_internet_start = time.time()
            return False
    
    def get_no_internet_duration(self):
        if self.no_internet_start:
            return time.time() - self.no_internet_start
        return 0
    
    def connect_to_wifi(self, ssid):
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags = subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            subprocess.run(f'netsh wlan connect name="{ssid}"', shell=True, capture_output=True, timeout=3, startupinfo=startupinfo, creationflags=subprocess.CREATE_NO_WINDOW)
            time.sleep(1.5)
            return self.get_current_wifi() == ssid
        except:
            return False
    
    def get_uptime_string(self):
        seconds = int((datetime.now() - self.start_time).total_seconds())
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hours}ч {minutes}м {secs}с"
    
    def get_system_load(self):
        try:
            import psutil
            return psutil.cpu_percent(interval=0.5)
        except:
            return 0

# ========== ОСНОВНОЕ ПРИЛОЖЕНИЕ (ЛЁГКОЕ) ==========
class NetworkWatcherApp:
    def __init__(self):
        self.db = Database()
        self.network = NetworkManager(self.db)
        self.queue = MessageQueue(QUEUE_FILE)
        self.running = True
        self.monitoring = True
        self.current_interval = 0
        self.stable_start = None
        self.last_status = None
        self.switch_in_progress = False
        
        # Создаём окно (компактное)
        self.root = tk.Tk()
        self.root.title("Network Watcher")
        self.root.geometry("850x650")
        self.root.minsize(800, 600)
        
        # Обработчик закрытия
        self.root.protocol('WM_DELETE_WINDOW', self.hide_window)
        self.root.withdraw()  # Сразу сворачиваем
        
        # Создаём трей
        self.create_tray()
        
        # Создаём интерфейс (7 вкладок - оптимизировано)
        self.create_notebook()
        
        # Запускаем мониторинг
        self.start_monitoring()
        
        # Добавляем в автозагрузку
        self.add_to_startup()
        
        logger.info("=== Network Watcher ЛЁГКАЯ ВЕРСИЯ ЗАПУЩЕНА ===")
    
    def create_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
            
            size = 48
            image = Image.new('RGB', (size, size), '#2ecc71')
            draw = ImageDraw.Draw(image)
            draw.ellipse([6, 6, size-6, size-6], fill='#27ae60')
            draw.rectangle([size//2-6, size//2-3, size//2+6, size//2+3], fill='white')
            draw.rectangle([size//2-3, size//2-6, size//2+3, size//2+6], fill='white')
            
            menu = pystray.Menu(
                pystray.MenuItem('📊 Показать', self.show_window),
                pystray.MenuItem('📡 Статус', self.show_status),
                pystray.MenuItem('🔄 Синхр.', self.sync_networks),
                pystray.MenuItem('Разделитель', None),
                pystray.MenuItem('❌ Выход', self.quit_app)
            )
            self.tray_icon = pystray.Icon("network_watcher", image, "Network Watcher", menu)
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
        except:
            pass
    
    def create_notebook(self):
        """7 оптимизированных вкладок"""
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=3, pady=3)
        
        # Вкладка 1: Статус (главная)
        self.create_status_tab()
        self.report_tab_created("1. СТАТУС")
        
        # Вкладка 2: Wi-Fi сети
        self.create_networks_tab()
        self.report_tab_created("2. WI-FI СЕТИ")
        
        # Вкладка 3: Триггеры
        self.create_triggers_tab()
        self.report_tab_created("3. ТРИГГЕРЫ")
        
        # Вкладка 4: История
        self.create_history_tab()
        self.report_tab_created("4. ИСТОРИЯ")
        
        # Вкладка 5: Статистика
        self.create_stats_tab()
        self.report_tab_created("5. СТАТИСТИКА")
        
        # Вкладка 6: Настройки
        self.create_settings_tab()
        self.report_tab_created("6. НАСТРОЙКИ")
        
        # Вкладка 7: Лог
        self.create_log_tab()
        self.report_tab_created("7. ЛОГ")
        
        self.add_log("✅ Все 7 вкладок созданы", "success")
    
    def report_tab_created(self, name):
        """Отчёт о создании вкладки"""
        print(f"   ✅ {name} - создана")
        self.root.update()
    
    def create_status_tab(self):
        """Вкладка 1: Статус (главная)"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="📊 Статус")
        
        # KPI карточки
        kpi_frame = ttk.Frame(tab)
        kpi_frame.pack(fill=tk.X, pady=10, padx=10)
        
        self.kpi_labels = {}
        kpis = [
            ("🌐 Сеть", "network", ""),
            ("📶 Сигнал", "signal", "%"),
            ("🌍 Интернет", "internet", ""),
            ("🔄 Переключ.", "switches", ""),
            ("⏱ Аптайм", "uptime", ""),
            ("📦 Очередь", "queue", "")
        ]
        
        for i, (title, key, unit) in enumerate(kpis):
            frame = ttk.Frame(kpi_frame, relief=tk.RIDGE, borderwidth=1)
            frame.grid(row=i//3, column=i%3, padx=5, pady=5, sticky="nsew")
            kpi_frame.columnconfigure(i%3, weight=1)
            ttk.Label(frame, text=title, font=('Arial', 9)).pack(pady=(5, 0))
            self.kpi_labels[key] = ttk.Label(frame, text="--", font=('Arial', 12, 'bold'))
            self.kpi_labels[key].pack()
            ttk.Label(frame, text=unit, font=('Arial', 8)).pack(pady=(0, 5))
        
        # Текущий статус
        status_frame = ttk.LabelFrame(tab, text="📡 Текущий статус", padding=10)
        status_frame.pack(fill=tk.BOTH, expand=True, pady=10, padx=10)
        
        self.status_text = tk.Text(status_frame, height=6, font=('Consolas', 10))
        self.status_text.pack(fill=tk.BOTH, expand=True)
        
        # Кнопки управления
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, pady=10, padx=10)
        
        self.toggle_btn = ttk.Button(btn_frame, text="⏸ Пауза", command=self.toggle_monitoring)
        self.toggle_btn.pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="🔄 Синхронизация", command=self.sync_networks).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="📤 Отправить", command=self.flush_queue).pack(side=tk.LEFT, padx=5)
        
        self.update_status_tab()
    
    def create_networks_tab(self):
        """Вкладка 2: Wi-Fi сети"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="📡 Wi-Fi")
        
        # Список сетей
        columns = ("ssid", "priority", "success")
        self.networks_tree = ttk.Treeview(tab, columns=columns, show="headings", height=12)
        self.networks_tree.heading("ssid", text="SSID")
        self.networks_tree.heading("priority", text="Приоритет")
        self.networks_tree.heading("success", text="Успехов")
        self.networks_tree.column("ssid", width=250)
        self.networks_tree.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(btn_frame, text="➕ Добавить", command=self.add_network).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🗑 Удалить", command=self.remove_network).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="⭐ Приоритет", command=self.set_priority).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🔌 Подключить", command=self.connect_network).pack(side=tk.LEFT, padx=2)
        
        self.update_networks()
    
    def create_triggers_tab(self):
        """Вкладка 3: Триггеры (6 шаблонов)"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="⚙️ Триггеры")
        
        # Список триггеров
        columns = ("icon", "name", "condition", "action", "triggers", "enabled")
        self.triggers_tree = ttk.Treeview(tab, columns=columns, show="headings", height=10)
        self.triggers_tree.heading("icon", text="")
        self.triggers_tree.heading("name", text="Название")
        self.triggers_tree.heading("condition", text="Условие")
        self.triggers_tree.heading("action", text="Действие")
        self.triggers_tree.heading("triggers", text="Сраб.")
        self.triggers_tree.heading("enabled", text="Вкл")
        self.triggers_tree.column("icon", width=40)
        self.triggers_tree.column("name", width=150)
        self.triggers_tree.column("condition", width=150)
        self.triggers_tree.column("action", width=100)
        self.triggers_tree.column("triggers", width=60)
        self.triggers_tree.column("enabled", width=50)
        self.triggers_tree.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(btn_frame, text="🔄 Вкл/Выкл", command=self.toggle_trigger).pack(side=tk.LEFT, padx=2)
        
        self.update_triggers()
    
    def create_history_tab(self):
        """Вкладка 4: История переключений"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="📜 История")
        
        columns = ("time", "from", "to", "duration", "success")
        self.history_tree = ttk.Treeview(tab, columns=columns, show="headings", height=15)
        self.history_tree.heading("time", text="Время")
        self.history_tree.heading("from", text="Откуда")
        self.history_tree.heading("to", text="Куда")
        self.history_tree.heading("duration", text="Длит.")
        self.history_tree.heading("success", text="Успех")
        self.history_tree.column("time", width=140)
        self.history_tree.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(btn_frame, text="🔄 Обновить", command=self.update_history).pack(side=tk.LEFT)
        
        self.update_history()
    
    def create_stats_tab(self):
        """Вкладка 5: Статистика"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="📊 Статистика")
        
        self.stats_text = tk.Text(tab, height=12, font=('Consolas', 10))
        self.stats_text.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        self.update_stats()
    
    def create_settings_tab(self):
        """Вкладка 6: Настройки"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="🔧 Настройки")
        
        # Telegram
        tele_frame = ttk.LabelFrame(tab, text="Telegram", padding=10)
        tele_frame.pack(fill=tk.X, pady=10, padx=10)
        
        ttk.Label(tele_frame, text="Bot Token:").grid(row=0, column=0, sticky=tk.W)
        self.token_entry = ttk.Entry(tele_frame, width=50)
        self.token_entry.insert(0, TELEGRAM_BOT_TOKEN)
        self.token_entry.grid(row=0, column=1, padx=10)
        
        ttk.Label(tele_frame, text="Chat ID:").grid(row=1, column=0, sticky=tk.W)
        self.chat_entry = ttk.Entry(tele_frame, width=50)
        self.chat_entry.insert(0, TELEGRAM_CHAT_ID)
        self.chat_entry.grid(row=1, column=1, padx=10)
        
        ttk.Button(tele_frame, text="📨 Тест", command=self.test_telegram).grid(row=2, column=1, sticky=tk.E, pady=10)
        
        # Автозагрузка
        auto_frame = ttk.LabelFrame(tab, text="Автозагрузка", padding=10)
        auto_frame.pack(fill=tk.X, pady=10, padx=10)
        
        self.auto_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(auto_frame, text="Запускать при старте Windows", variable=self.auto_var, command=self.toggle_autostart).pack()
    
    def create_log_tab(self):
        """Вкладка 7: Лог событий"""
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="📝 Лог")
        
        self.log_text = scrolledtext.ScrolledText(tab, font=('Consolas', 9))
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.log_text.tag_config('error', foreground='red')
        self.log_text.tag_config('success', foreground='green')
        self.log_text.tag_config('warning', foreground='orange')
        
        self.load_logs()
    
    def add_log(self, message, level="info"):
        """Добавление в лог"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n", level)
        self.log_text.see(tk.END)
        logger.info(message)
        
        # Ограничение лога
        if int(self.log_text.index('end-1c').split('.')[0]) > MAX_LOG_LINES:
            self.log_text.delete('1.0', '50.0')
    
    def load_logs(self):
        """Загрузка логов из файла"""
        try:
            log_file = os.path.join(LOG_DIR, "network_watcher.log")
            if os.path.exists(log_file):
                with open(log_file, 'r', encoding='utf-8') as f:
                    lines = f.readlines()[-MAX_LOG_LINES:]
                    for line in lines:
                        level = "info"
                        if "ERROR" in line:
                            level = "error"
                        elif "SUCCESS" in line:
                            level = "success"
                        elif "WARNING" in line:
                            level = "warning"
                        self.log_text.insert(tk.END, line, level)
                self.log_text.see(tk.END)
        except:
            pass
    
    def update_status_tab(self):
        """Обновление статусной вкладки"""
        try:
            current = self.network.get_current_wifi() or "Нет"
            signal = self.network.get_signal_quality()
            internet = "✅ ДА" if self.network.has_internet() else "❌ НЕТ"
            uptime = self.network.get_uptime_string()
            queue = self.queue.size()
            total, success = self.db.get_stats()
            
            self.kpi_labels['network'].config(text=current[:20])
            self.kpi_labels['signal'].config(text=f"{signal}%")
            self.kpi_labels['internet'].config(text=internet)
            self.kpi_labels['switches'].config(text=str(total))
            self.kpi_labels['uptime'].config(text=uptime)
            self.kpi_labels['queue'].config(text=str(queue))
            
            status_msg = f"""
╔════════════════════════════════════════════════════════╗
║                    ТЕКУЩИЙ СТАТУС                      ║
╠════════════════════════════════════════════════════════╣
║  🌐 Сеть:      {current:<35}║
║  📶 Сигнал:    {signal}%                                         ║
║  🌍 Интернет:  {internet}                                         ║
║  🔄 Переключений всего: {total} (успешно: {success})                    ║
║  ⏱ Время работы: {uptime}                                         ║
║  📦 Очередь:   {queue}                                            ║
╚════════════════════════════════════════════════════════╝
"""
            self.status_text.delete(1.0, tk.END)
            self.status_text.insert(1.0, status_msg)
            
            self.root.after(3000, self.update_status_tab)
        except:
            self.root.after(3000, self.update_status_tab)
    
    def update_networks(self):
        """Обновление списка сетей"""
        for item in self.networks_tree.get_children():
            self.networks_tree.delete(item)
        for net in self.db.get_networks():
            self.networks_tree.insert("", tk.END, values=net)
    
    def update_triggers(self):
        """Обновление списка триггеров"""
        for item in self.triggers_tree.get_children():
            self.triggers_tree.delete(item)
        for cond in self.db.get_conditions():
            cond_id, name, ctype, op, val, action, enabled, triggers, icon = cond
            cond_text = f"{ctype} {op} {val}"
            action_text = "📨 Telegram" if action == "telegram" else "🔔 Уведомление"
            enabled_text = "✅" if enabled else "❌"
            self.triggers_tree.insert("", tk.END, values=(icon, name, cond_text, action_text, triggers, enabled_text), tags=(cond_id,))
    
    def update_history(self):
        """Обновление истории"""
        for item in self.history_tree.get_children():
            self.history_tree.delete(item)
        for h in self.db.get_switch_history():
            timestamp, from_ssid, to_ssid, duration, success = h
            success_str = "✅" if success else "❌"
            self.history_tree.insert("", 0, values=(timestamp[11:19], from_ssid or "-", to_ssid or "-", f"{duration}с", success_str))
    
    def update_stats(self):
        """Обновление статистики"""
        total, success = self.db.get_stats()
        stats_msg = f"""
╔════════════════════════════════════════════════════════╗
║                    СТАТИСТИКА                          ║
╠════════════════════════════════════════════════════════╣
║                                                        ║
║  🔄 Всего переключений:    {total:<30}║
║  ✅ Успешных:              {success:<30}║
║  ❌ Неудачных:             {total - success:<30}║
║  📊 Процент успеха:        {(success/total*100 if total>0 else 100):.1f}%{' ':<28}║
║                                                        ║
╚════════════════════════════════════════════════════════╝
"""
        self.stats_text.delete(1.0, tk.END)
        self.stats_text.insert(1.0, stats_msg)
        self.root.after(30000, self.update_stats)
    
    def toggle_trigger(self):
        """Вкл/Выкл триггера"""
        selected = self.triggers_tree.selection()
        if selected:
            cond_id = self.triggers_tree.item(selected[0])['tags'][0]
            self.db.toggle_condition(cond_id)
            self.update_triggers()
            self.add_log("🔄 Состояние триггера изменено", "info")
    
    def try_switch_network(self):
        """Автоматическое переключение"""
        if self.switch_in_progress:
            return False
        
        self.switch_in_progress = True
        try:
            networks = self.db.get_networks()
            current = self.network.get_current_wifi()
            start_time = time.time()
            
            for net in networks:
                ssid, priority, _ = net
                if ssid == current:
                    continue
                
                self.add_log(f"🔄 Пробую: {ssid}")
                
                if self.network.connect_to_wifi(ssid):
                    time.sleep(1.5)
                    if self.network.has_internet():
                        duration = int(time.time() - start_time)
                        self.add_log(f"✅ Переключился на {ssid} за {duration}с", "success")
                        self.db.add_switch_history(current, ssid, duration, 1)
                        self.db.update_success(ssid, True)
                        self.queue.add(f"🔄 Автопереключение\n❌ Было: {current}\n✅ Стало: {ssid}\n⏱ {duration}с")
                        self.update_history()
                        self.update_networks()
                        self.switch_in_progress = False
                        return True
                    else:
                        self.db.update_success(ssid, False)
            self.switch_in_progress = False
            return False
        except:
            self.switch_in_progress = False
            return False
    
    def condition_check_loop(self):
        """Проверка условий (триггеров)"""
        while self.running:
            try:
                metrics = {
                    'signal_quality': self.network.get_signal_quality(),
                    'packet_loss': self.network.measure_packet_loss() or 0,
                    'no_internet': self.network.get_no_internet_duration(),
                    'ping_ms': self.network.get_ping(),
                    'cpu_percent': self.network.get_system_load(),
                    'no_network': 0 if self.network.get_current_wifi() else 30
                }
                
                conditions = self.db.get_conditions()
                for cond in conditions:
                    cond_id, name, ctype, op, val, action, enabled, triggers, icon = cond
                    if not enabled:
                        continue
                    
                    metric = metrics.get(ctype)
                    if metric is None:
                        continue
                    
                    triggered = False
                    if op == "<":
                        triggered = metric < val
                    elif op == ">":
                        triggered = metric > val
                    elif op == ">=":
                        triggered = metric >= val
                    elif op == "<=":
                        triggered = metric <= val
                    
                    if triggered:
                        self.db.record_trigger(cond_id)
                        msg = f"{icon} {name}: {metric:.1f}"
                        
                        if action == "telegram":
                            self.queue.add(msg)
                        elif action == "notify":
                            self.show_notification(name, f"Значение: {metric:.1f}")
                        
                        self.add_log(f"⚠️ {msg}", "warning")
                
                time.sleep(15)
            except:
                time.sleep(30)
    
    def monitor_loop(self):
        """Основной цикл мониторинга"""
        last_sync = 0
        stability_counter = 0
        
        while self.running and self.monitoring:
            try:
                now = time.time()
                
                # Синхронизация раз в сутки
                if now - last_sync >= SYNC_INTERVAL:
                    windows_nets = self.network.get_windows_networks()
                    added = self.db.sync_with_windows(windows_nets)
                    if added > 0:
                        self.add_log(f"🔄 Добавлено {added} сетей")
                        self.update_networks()
                    last_sync = now
                
                internet = self.network.has_internet()
                
                if internet:
                    if self.last_status != "OK":
                        self.add_log("✅ Интернет восстановлен", "success")
                        self.last_status = "OK"
                        self.stable_start = now
                        sent = self.queue.send_all()
                        if sent > 0:
                            self.add_log(f"📤 Отправлено {sent} сообщений")
                    
                    if self.stable_start and (now - self.stable_start) >= STABLE_TIME_REQUIRED:
                        if self.current_interval < len(INTERVALS) - 1:
                            self.current_interval += 1
                            self.stable_start = now
                else:
                    if self.last_status != "ERROR":
                        duration = self.network.get_no_internet_duration()
                        self.add_log(f"⚠️ НЕТ ИНТЕРНЕТА! Потеря {int(duration)}с", "error")
                        self.last_status = "ERROR"
                        self.current_interval = 0
                        self.stable_start = None
                        
                        if self.try_switch_network():
                            self.last_status = "OK"
                            self.stable_start = time.time()
                            self.add_log("✅ Сеть переключена", "success")
                
                time.sleep(INTERVALS[self.current_interval])
                
            except Exception as e:
                self.add_log(f"❌ Ошибка: {e}", "error")
                time.sleep(10)
    
    def start_monitoring(self):
        """Запуск мониторинга"""
        threading.Thread(target=self.monitor_loop, daemon=True).start()
        threading.Thread(target=self.condition_check_loop, daemon=True).start()
        self.add_log("🟢 Мониторинг запущен", "success")
    
    def toggle_monitoring(self):
        """Пауза/возобновление"""
        self.monitoring = not self.monitoring
        if self.monitoring:
            self.toggle_btn.config(text="⏸ Пауза")
            self.start_monitoring()
            self.add_log("▶️ Мониторинг возобновлён")
        else:
            self.toggle_btn.config(text="▶️ Старт")
            self.add_log("⏸ Мониторинг на паузе")
    
    def add_network(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("Добавить сеть")
        dialog.geometry("300x150")
        dialog.transient(self.root)
        
        ttk.Label(dialog, text="SSID:").pack(pady=(10, 0))
        ssid_entry = ttk.Entry(dialog, width=30)
        ssid_entry.pack(pady=5)
        
        ttk.Label(dialog, text="Приоритет:").pack()
        priority_entry = ttk.Entry(dialog, width=10)
        priority_entry.insert(0, "0")
        priority_entry.pack(pady=5)
        
        def save():
            ssid = ssid_entry.get().strip()
            priority = int(priority_entry.get() or "0")
            if ssid:
                self.db.add_network(ssid, priority)
                self.update_networks()
                self.add_log(f"➕ Добавлена: {ssid} (приор:{priority})", "success")
                dialog.destroy()
        
        ttk.Button(dialog, text="Добавить", command=save).pack(pady=10)
    
    def remove_network(self):
        selected = self.networks_tree.selection()
        if selected:
            ssid = self.networks_tree.item(selected[0])['values'][0]
            if messagebox.askyesno("Удаление", f"Удалить '{ssid}'?"):
                self.db.remove_network(ssid)
                self.update_networks()
                self.add_log(f"🗑 Удалена: {ssid}", "warning")
    
    def set_priority(self):
        selected = self.networks_tree.selection()
        if not selected:
            messagebox.showwarning("Выберите сеть", "Выберите сеть")
            return
        
        ssid = self.networks_tree.item(selected[0])['values'][0]
        dialog = tk.Toplevel(self.root)
        dialog.title("Приоритет")
        dialog.geometry("250x120")
        dialog.transient(self.root)
        
        ttk.Label(dialog, text=f"Приоритет для {ssid}:").pack(pady=10)
        priority_entry = ttk.Entry(dialog, width=10)
        priority_entry.pack()
        
        def save():
            priority = int(priority_entry.get() or "0")
            self.db.update_priority(ssid, priority)
            self.update_networks()
            self.add_log(f"⭐ Приоритет {ssid} = {priority}")
            dialog.destroy()
        
        ttk.Button(dialog, text="Сохранить", command=save).pack(pady=10)
    
    def connect_network(self):
        selected = self.networks_tree.selection()
        if selected:
            ssid = self.networks_tree.item(selected[0])['values'][0]
            self.add_log(f"🔌 Подключение к {ssid}...")
            if self.network.connect_to_wifi(ssid):
                self.add_log(f"✅ Подключен к {ssid}", "success")
                self.update_networks()
            else:
                self.add_log(f"❌ Не удалось подключиться", "error")
    
    def sync_networks(self, icon=None, item=None):
        def sync():
            self.add_log("🔄 Синхронизация...")
            windows_nets = self.network.get_windows_networks()
            added = self.db.sync_with_windows(windows_nets)
            self.update_networks()
            self.add_log(f"✅ Добавлено {added} сетей", "success")
        
        threading.Thread(target=sync, daemon=True).start()
    
    def flush_queue(self):
        sent = self.queue.send_all()
        if sent > 0:
            self.add_log(f"📤 Отправлено {sent} сообщений", "success")
        else:
            self.add_log("📭 Очередь пуста", "info")
    
    def test_telegram(self):
        token = self.token_entry.get()
        chat_id = self.chat_entry.get()
        try:
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            response = requests.post(url, json={"chat_id": chat_id, "text": "✅ Тест от Network Watcher"}, timeout=10)
            if response.status_code == 200:
                messagebox.showinfo("Успех", "Сообщение отправлено!")
                self.add_log("📨 Тестовое сообщение отправлено в Telegram", "success")
            else:
                messagebox.showerror("Ошибка", f"Код: {response.status_code}")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
    
    def toggle_autostart(self):
        if self.auto_var.get():
            self.add_to_startup()
        else:
            self.remove_from_startup()
    
    def add_to_startup(self):
        try:
            script_path = os.path.abspath(sys.argv[0])
            vbs_path = os.path.join(os.path.dirname(script_path), "Network_Watcher.vbs")
            
            if not os.path.exists(vbs_path):
                vbs_content = f'CreateObject("WScript.Shell").Run "pythonw.exe ""{script_path}""", 0, False'
                with open(vbs_path, 'w', encoding='ascii') as f:
                    f.write(vbs_content)
            
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "NetworkWatcher", 0, winreg.REG_SZ, vbs_path)
            
            self.add_log("✅ Добавлено в автозагрузку", "success")
        except:
            pass
    
    def remove_from_startup(self):
        try:
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, "NetworkWatcher")
            self.add_log("Удалено из автозагрузки")
        except:
            pass
    
    def show_status(self, icon=None, item=None):
        current = self.network.get_current_wifi() or "Нет"
        internet = "есть" if self.network.has_internet() else "нет"
        signal = self.network.get_signal_quality()
        self.show_notification("Network Watcher", f"🌐 {current}\n🌍 Интернет: {internet}\n📶 Сигнал: {signal}%")
    
    def show_notification(self, title, message):
        try:
            from win10toast import ToastNotifier
            toaster = ToastNotifier()
            toaster.show_toast(title, message, duration=3)
        except:
            pass
    
    def show_window(self, icon=None, item=None):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
    
    def hide_window(self):
        self.root.withdraw()
    
    def quit_app(self, icon=None, item=None):
        if messagebox.askyesno("Выход", "Закрыть программу?"):
            self.running = False
            if hasattr(self, 'tray_icon'):
                self.tray_icon.stop()
            self.root.quit()
            self.root.destroy()
            os._exit(0)
    
    def run(self):
        self.root.mainloop()

if __name__ == "__main__":
    # Установка минимальных зависимостей
    try:
        import psutil
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "psutil", "--quiet"], capture_output=True)
    try:
        import pystray
        from PIL import Image
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "pystray", "pillow", "--quiet"], capture_output=True)
    
    app = NetworkWatcherApp()
    app.run()
