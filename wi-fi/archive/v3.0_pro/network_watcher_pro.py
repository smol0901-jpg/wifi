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
from tkinter import ttk, scrolledtext, messagebox, font
from datetime import datetime, timedelta
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import queue
import psutil
import speedtest
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib import style
import logging
from logging.handlers import RotatingFileHandler

# ========== КОНФИГУРАЦИЯ ==========
TELEGRAM_BOT_TOKEN = "6706048508:AAFTvnY6Z2dxQVFWb5w0XXVKRYLBEHrXWAM"
TELEGRAM_CHAT_ID = "-1003809082245"
LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
DB_PATH = os.path.join(os.path.dirname(__file__), "wifi_networks.db")
QUEUE_FILE = os.path.join(os.path.dirname(__file__), "message_queue.json")
STATS_DB = os.path.join(os.path.dirname(__file__), "statistics.db")

# Адаптивные интервалы
INTERVALS = [3, 10, 20, 30, 60, 120, 300, 600, 900]
INTERVAL_NAMES = ["3 сек", "10 сек", "20 сек", "30 сек", "1 мин", "2 мин", "5 мин", "10 мин", "15 мин"]
STABLE_TIME_REQUIRED = 180
SYNC_INTERVAL = 86400  # 1 раз в сутки

# Стиль графиков
style.use('ggplot')
# ================================

os.makedirs(LOG_DIR, exist_ok=True)
logger = logging.getLogger("NetworkWatcherPro")
logger.setLevel(logging.INFO)
handler = RotatingFileHandler(os.path.join(LOG_DIR, "network_watcher.log"), maxBytes=10*1024*1024, backupCount=2, encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)

@dataclass
class ConditionTemplate:
    """Шаблон условия"""
    name: str
    description: str
    condition_type: str
    operator: str
    default_value: float
    action: str
    icon: str
    color: str

class ConditionTemplates:
    """Готовые шаблоны условий"""
    
    TEMPLATES = [
        ConditionTemplate(
            name="Низкая скорость интернета",
            description="Срабатывает когда скорость скачивания падает ниже указанной",
            condition_type="speed_download",
            operator="<",
            default_value=10.0,
            action="send_telegram",
            icon="🐌",
            color="#e74c3c"
        ),
        ConditionTemplate(
            name="Высокий пинг",
            description="Срабатывает при высоком пинге (задержке)",
            condition_type="ping_ms",
            operator=">",
            default_value=100.0,
            action="windows_notify",
            icon="⚠️",
            color="#f39c12"
        ),
        ConditionTemplate(
            name="Слабый сигнал Wi-Fi",
            description="Срабатывает когда качество сигнала падает",
            condition_type="signal_quality",
            operator="<",
            default_value=30.0,
            action="change_network",
            icon="📡",
            color="#e67e22"
        ),
        ConditionTemplate(
            name="Потеря пакетов",
            description="Срабатывает при большой потере пакетов",
            condition_type="packet_loss",
            operator=">",
            default_value=10.0,
            action="send_telegram",
            icon="📦",
            color="#c0392b"
        ),
        ConditionTemplate(
            name="Высокая нагрузка CPU",
            description="Срабатывает при высокой загрузке процессора",
            condition_type="cpu_percent",
            operator=">",
            default_value=80.0,
            action="windows_notify",
            icon="🔥",
            color="#e74c3c"
        ),
        ConditionTemplate(
            name="Потеря интернета",
            description="Срабатывает при длительном отсутствии интернета",
            condition_type="no_internet_seconds",
            operator=">",
            default_value=60.0,
            action="send_telegram",
            icon="🚨",
            color="#ff0000"
        )
    ]

class DatabaseManager:
    """Управление базами данных"""
    
    def __init__(self):
        self.init_network_db()
        self.init_stats_db()
        self.init_conditions()
    
    def init_network_db(self):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS wifi_networks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ssid TEXT UNIQUE NOT NULL,
                priority INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                fail_count INTEGER DEFAULT 0,
                is_enabled INTEGER DEFAULT 1,
                added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_connected TIMESTAMP,
                password TEXT
            )
        ''')
        conn.commit()
        conn.close()
    
    def init_stats_db(self):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        
        # Таблица метрик сети
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS network_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                ssid TEXT,
                signal_quality INTEGER,
                speed_download REAL,
                speed_upload REAL,
                ping_ms INTEGER,
                ip_address TEXT,
                packet_loss REAL
            )
        ''')
        
        # Таблица системных метрик
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS system_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                cpu_percent REAL,
                memory_percent REAL,
                disk_usage REAL,
                network_sent REAL,
                network_recv REAL,
                temperature REAL
            )
        ''')
        
        # Таблица событий
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                event_type TEXT,
                description TEXT,
                ssid TEXT,
                success INTEGER,
                severity TEXT DEFAULT 'info'
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def init_conditions(self):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS conditions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                description TEXT,
                condition_type TEXT,
                operator TEXT,
                value REAL,
                action TEXT,
                action_param TEXT,
                enabled INTEGER DEFAULT 1,
                created_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_triggered TIMESTAMP,
                trigger_count INTEGER DEFAULT 0,
                icon TEXT,
                color TEXT
            )
        ''')
        
        # Проверяем есть ли шаблоны, если нет - добавляем
        cursor.execute("SELECT COUNT(*) FROM conditions")
        if cursor.fetchone()[0] == 0:
            for template in ConditionTemplates.TEMPLATES:
                cursor.execute('''
                    INSERT INTO conditions 
                    (name, description, condition_type, operator, value, action, icon, color, enabled)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    template.name, template.description, template.condition_type,
                    template.operator, template.default_value, template.action,
                    template.icon, template.color, 1
                ))
        
        conn.commit()
        conn.close()
    
    def get_all_networks(self) -> List[Tuple]:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('SELECT ssid, priority, success_count, is_enabled FROM wifi_networks ORDER BY priority DESC')
        result = cursor.fetchall()
        conn.close()
        return result
    
    def add_network(self, ssid: str, priority: int = 0, password: str = None):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('INSERT OR IGNORE INTO wifi_networks (ssid, priority, password) VALUES (?, ?, ?)',
                      (ssid, priority, password))
        conn.commit()
        conn.close()
    
    def remove_network(self, ssid: str):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('DELETE FROM wifi_networks WHERE ssid = ?', (ssid,))
        conn.commit()
        conn.close()
    
    def update_priority(self, ssid: str, priority: int):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('UPDATE wifi_networks SET priority = ? WHERE ssid = ?', (priority, ssid))
        conn.commit()
        conn.close()
    
    def sync_with_windows(self, windows_networks: List[str]) -> int:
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
    
    def get_conditions(self, enabled_only: bool = True) -> List[Dict]:
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        query = 'SELECT id, name, description, condition_type, operator, value, action, action_param, enabled, icon, color, trigger_count FROM conditions'
        if enabled_only:
            query += ' WHERE enabled = 1'
        cursor.execute(query)
        columns = ['id', 'name', 'description', 'condition_type', 'operator', 'value', 'action', 'action_param', 'enabled', 'icon', 'color', 'trigger_count']
        result = [dict(zip(columns, row)) for row in cursor.fetchall()]
        conn.close()
        return result
    
    def add_condition(self, condition: Dict):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO conditions (name, description, condition_type, operator, value, action, action_param, icon, color)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            condition['name'], condition.get('description', ''),
            condition['condition_type'], condition['operator'],
            condition['value'], condition['action'],
            condition.get('action_param', ''),
            condition.get('icon', '⚙️'), condition.get('color', '#95a5a6')
        ))
        conn.commit()
        conn.close()
    
    def update_condition(self, condition_id: int, updates: Dict):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        for key, value in updates.items():
            cursor.execute(f'UPDATE conditions SET {key} = ? WHERE id = ?', (value, condition_id))
        conn.commit()
        conn.close()
    
    def delete_condition(self, condition_id: int):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('DELETE FROM conditions WHERE id = ?', (condition_id,))
        conn.commit()
        conn.close()
    
    def toggle_condition(self, condition_id: int):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('UPDATE conditions SET enabled = NOT enabled WHERE id = ?', (condition_id,))
        conn.commit()
        conn.close()
    
    def record_trigger(self, condition_id: int):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE conditions 
            SET trigger_count = trigger_count + 1, last_triggered = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (condition_id,))
        conn.commit()
        conn.close()
    
    def add_event(self, event_type: str, description: str, ssid: str = None, success: int = None, severity: str = 'info'):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO events (event_type, description, ssid, success, severity)
            VALUES (?, ?, ?, ?, ?)
        ''', (event_type, description, ssid, success, severity))
        conn.commit()
        conn.close()
    
    def get_stats_for_period(self, hours: int = 24) -> Dict:
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT 
                AVG(speed_download) as avg_down,
                AVG(speed_upload) as avg_up,
                AVG(ping_ms) as avg_ping,
                AVG(signal_quality) as avg_signal,
                COUNT(*) as samples,
                MAX(speed_download) as max_down,
                MIN(speed_download) as min_down
            FROM network_metrics 
            WHERE timestamp > datetime('now', '-' || ? || ' hours')
        ''', (hours,))
        result = cursor.fetchone()
        
        cursor.execute('SELECT COUNT(*) FROM events WHERE timestamp > datetime("now", "-24 hours")')
        events_24h = cursor.fetchone()[0]
        
        conn.close()
        return {
            'avg_download': result[0] or 0,
            'avg_upload': result[1] or 0,
            'avg_ping': result[2] or 0,
            'avg_signal': result[3] or 0,
            'samples': result[4] or 0,
            'max_download': result[5] or 0,
            'min_download': result[6] or 0,
            'events_24h': events_24h
        }

class MessageQueue:
    def __init__(self, queue_file: str):
        self.queue_file = queue_file
        self.queue = queue.Queue()
        self.lock = threading.Lock()
        self.load_queue()
    
    def load_queue(self):
        try:
            if os.path.exists(self.queue_file):
                with open(self.queue_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for msg in data.get('messages', []):
                        self.queue.put(msg)
        except:
            pass
    
    def save_queue(self):
        try:
            messages = []
            temp_queue = queue.Queue()
            while not self.queue.empty():
                msg = self.queue.get()
                messages.append(msg)
                temp_queue.put(msg)
            self.queue = temp_queue
            with open(self.queue_file, 'w', encoding='utf-8') as f:
                json.dump({'messages': messages[-100:]}, f, ensure_ascii=False, indent=2)
        except:
            pass
    
    def add_message(self, message: str):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        full_message = f"[{timestamp}]\n{message}"
        self.queue.put(full_message)
        self.save_queue()
    
    def get_all_messages(self) -> List[str]:
        messages = []
        temp_queue = queue.Queue()
        while not self.queue.empty():
            msg = self.queue.get()
            messages.append(msg)
            temp_queue.put(msg)
        self.queue = temp_queue
        return messages
    
    def clear(self):
        while not self.queue.empty():
            self.queue.get()
        self.save_queue()
    
    def size(self) -> int:
        return self.queue.qsize()

class NetworkManager:
    """Управление сетевыми операциями"""
    
    def __init__(self, db: DatabaseManager):
        self.db = db
        self.cache = {}
        self.cache_time = {}
    
    def run_cmd(self, command: List[str], timeout: int = 5) -> str:
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding='cp866', timeout=timeout)
            return result.stdout
        except:
            return ""
    
    def get_windows_networks(self) -> List[str]:
        cache_key = 'windows_networks'
        if cache_key in self.cache and (time.time() - self.cache_time.get(cache_key, 0)) < 60:
            return self.cache[cache_key]
        
        output = self.run_cmd(["netsh", "wlan", "show", "profiles"])
        networks = []
        for line in output.split('\n'):
            if ':' in line and ('Все профили пользователей' in line or 'All User Profile' in line):
                ssid = line.split(':')[-1].strip()
                if ssid:
                    networks.append(ssid)
        
        self.cache[cache_key] = networks
        self.cache_time[cache_key] = time.time()
        return networks
    
    def get_current_wifi(self) -> Optional[str]:
        cache_key = 'current_wifi'
        if cache_key in self.cache and (time.time() - self.cache_time.get(cache_key, 0)) < 2:
            return self.cache[cache_key]
        
        output = self.run_cmd(["netsh", "wlan", "show", "interfaces"])
        for line in output.split('\n'):
            if 'SSID' in line and ':' in line:
                ssid = line.split(':')[-1].strip()
                if ssid:
                    self.cache[cache_key] = ssid
                    self.cache_time[cache_key] = time.time()
                    return ssid
        return None
    
    def get_signal_quality(self) -> Optional[int]:
        output = self.run_cmd(["netsh", "wlan", "show", "interfaces"])
        for line in output.split('\n'):
            if 'Signal' in line and ':' in line:
                signal = line.split(':')[-1].strip().replace('%', '')
                try:
                    return int(signal)
                except:
                    pass
        return None
    
    def get_ip_address(self) -> Optional[str]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except:
            return None
    
    def connect_to_wifi(self, ssid: str) -> bool:
        try:
            subprocess.run(f'netsh wlan connect name="{ssid}"', shell=True, capture_output=True, timeout=5)
            time.sleep(2)
            return self.get_current_wifi() == ssid
        except:
            return False
    
    def has_internet(self, timeout: int = 2) -> bool:
        try:
            requests.get("https://www.google.com", timeout=timeout)
            return True
        except:
            try:
                requests.get("https://ya.ru", timeout=timeout)
                return True
            except:
                return False

class MetricsCollector:
    """Сбор метрик системы и сети"""
    
    def __init__(self, db: DatabaseManager, network: NetworkManager):
        self.db = db
        self.network = network
        self.running = True
        self.last_speed_test = 0
    
    def measure_speed(self) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        """Измеряет скорость интернета"""
        try:
            st = speedtest.Speedtest()
            st.get_best_server()
            down = st.download() / 1_000_000
            up = st.upload() / 1_000_000
            ping = st.results.ping
            return down, up, ping
        except:
            return None, None, None
    
    def measure_packet_loss(self) -> Optional[float]:
        """Измеряет потерю пакетов"""
        try:
            result = subprocess.run(["ping", "-n", "10", "8.8.8.8"], capture_output=True, text=True, timeout=10)
            loss_match = re.search(r'Потеряно = (\d+)', result.stdout)
            if loss_match:
                lost = int(loss_match.group(1))
                return (lost / 10) * 100
            return 0.0
        except:
            return None
    
    def get_system_metrics(self) -> Dict:
        """Собирает системные метрики"""
        return {
            'cpu': psutil.cpu_percent(),
            'memory': psutil.virtual_memory().percent,
            'disk': psutil.disk_usage('/').percent,
            'network_sent': psutil.net_io_counters().bytes_sent,
            'network_recv': psutil.net_io_counters().bytes_recv
        }
    
    def collect_all(self) -> Dict:
        """Собирает все метрики"""
        current_wifi = self.network.get_current_wifi()
        signal = self.network.get_signal_quality()
        ip = self.network.get_ip_address()
        packet_loss = self.measure_packet_loss()
        
        # Скорость измеряем раз в 5 минут
        down, up, ping = None, None, None
        now = time.time()
        if now - self.last_speed_test >= 300:
            down, up, ping = self.measure_speed()
            self.last_speed_test = now
        
        # Сохраняем сетевые метрики
        self.db.add_network_metric(current_wifi, signal, down, up, ping, ip, packet_loss)
        
        # Системные метрики
        sys_metrics = self.get_system_metrics()
        self.db.add_system_metric(
            sys_metrics['cpu'], sys_metrics['memory'], sys_metrics['disk'],
            sys_metrics['network_sent'], sys_metrics['network_recv']
        )
        
        return {
            'ssid': current_wifi,
            'signal': signal,
            'download': down,
            'upload': up,
            'ping': ping,
            'ip': ip,
            'packet_loss': packet_loss,
            'cpu': sys_metrics['cpu'],
            'memory': sys_metrics['memory'],
            'disk': sys_metrics['disk']
        }
    
    def start(self):
        def collect_loop():
            while self.running:
                try:
                    self.collect_all()
                    time.sleep(60)  # Каждую минуту
                except:
                    time.sleep(60)
        
        threading.Thread(target=collect_loop, daemon=True).start()

class ConditionEngine:
    """Движок проверки условий"""
    
    def __init__(self, db: DatabaseManager, network: NetworkManager, message_queue: MessageQueue, on_trigger: callable):
        self.db = db
        self.network = network
        self.message_queue = message_queue
        self.on_trigger = on_trigger
        self.running = True
        self.no_internet_start = None
    
    def evaluate_condition(self, condition: Dict, metrics: Dict) -> bool:
        """Проверяет условие"""
        value = metrics.get(condition['condition_type'])
        if value is None:
            return False
        
        threshold = condition['value']
        operator = condition['operator']
        
        if operator == "<":
            return value < threshold
        elif operator == "<=":
            return value <= threshold
        elif operator == "=":
            return value == threshold
        elif operator == ">=":
            return value >= threshold
        elif operator == ">":
            return value > threshold
        return False
    
    def execute_action(self, condition: Dict, metric_value: float):
        """Выполняет действие условия"""
        message = f"{condition['icon']} **{condition['name']}**\n\n"
        message += f"📊 Значение: {metric_value}\n"
        message += f"⚙️ Порог: {condition['operator']} {condition['value']}\n"
        message += f"🕐 Время: {datetime.now().strftime('%H:%M:%S')}"
        
        action = condition['action']
        
        if action == "send_telegram":
            self.message_queue.add_message(message)
        elif action == "windows_notify":
            self.on_trigger("notification", message)
        elif action == "change_network":
            param = condition.get('action_param')
            if param:
                self.network.connect_to_wifi(param)
        
        self.db.add_event("condition_trigger", condition['name'], success=1, severity="warning")
        self.db.record_trigger(condition['id'])
        self.on_trigger("log", f"⚠️ {condition['name']}: {metric_value}")
    
    def check(self, metrics: Dict):
        """Проверяет все активные условия"""
        # Специальная обработка для потери интернета
        has_internet = self.network.has_internet()
        if not has_internet:
            if self.no_internet_start is None:
                self.no_internet_start = time.time()
            metrics['no_internet_seconds'] = time.time() - self.no_internet_start
        else:
            self.no_internet_start = None
            metrics['no_internet_seconds'] = 0
        
        conditions = self.db.get_conditions(enabled_only=True)
        for condition in conditions:
            if self.evaluate_condition(condition, metrics):
                value = metrics.get(condition['condition_type'])
                self.execute_action(condition, value)
    
    def start(self):
        def check_loop():
            while self.running:
                try:
                    metrics = {
                        'speed_download': 0,
                        'speed_upload': 0,
                        'ping_ms': 0,
                        'signal_quality': 0,
                        'packet_loss': 0,
                        'cpu_percent': 0,
                        'memory_percent': 0,
                        'disk_usage': 0
                    }
                    self.check(metrics)
                    time.sleep(10)
                except Exception as e:
                    logger.error(f"Condition check error: {e}")
                    time.sleep(30)
        
        threading.Thread(target=check_loop, daemon=True).start()

class DashboardFrame(ttk.Frame):
    """Дашборд с графиками"""
    
    def __init__(self, parent, db: DatabaseManager):
        super().__init__(parent)
        self.db = db
        self.create_widgets()
        self.update_loop()
    
    def create_widgets(self):
        # Верхняя панель с метриками
        metrics_frame = ttk.Frame(self)
        metrics_frame.pack(fill=tk.X, pady=5)
        
        self.metric_cards = {}
        metrics = [
            ("📥 Скачивание", "avg_down", "Мбит/с", "#2ecc71"),
            ("📤 Отправка", "avg_up", "Мбит/с", "#3498db"),
            ("⏱ Пинг", "avg_ping", "мс", "#e74c3c"),
            ("📡 Сигнал", "avg_signal", "%", "#f39c12"),
            ("📊 Событий", "events_24h", "за 24ч", "#9b59b6")
        ]
        
        for i, (title, key, unit, color) in enumerate(metrics):
            card = ttk.Frame(metrics_frame, relief=tk.RIDGE, borderwidth=1)
            card.grid(row=0, column=i, padx=3, sticky="nsew")
            metrics_frame.columnconfigure(i, weight=1)
            
            ttk.Label(card, text=title, font=('Arial', 9)).pack(pady=(5, 0))
            value_label = ttk.Label(card, text="--", font=('Arial', 16, 'bold'), foreground=color)
            value_label.pack()
            ttk.Label(card, text=unit, font=('Arial', 8)).pack(pady=(0, 5))
            
            self.metric_cards[key] = value_label
        
        # График скорости
        speed_frame = ttk.LabelFrame(self, text="Скорость интернета", padding=5)
        speed_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        
        self.speed_figure = Figure(figsize=(6, 3), dpi=80)
        self.speed_ax = self.speed_figure.add_subplot(111)
        self.speed_canvas = FigureCanvasTkAgg(self.speed_figure, speed_frame)
        self.speed_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        # График сигнала
        signal_frame = ttk.LabelFrame(self, text="Качество сигнала", padding=5)
        signal_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        
        self.signal_figure = Figure(figsize=(6, 2), dpi=80)
        self.signal_ax = self.signal_figure.add_subplot(111)
        self.signal_canvas = FigureCanvasTkAgg(self.signal_figure, signal_frame)
        self.signal_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
    
    def update_metrics(self):
        stats = self.db.get_stats_for_period(24)
        
        for key, label in self.metric_cards.items():
            value = stats.get(key, 0)
            if key in ['avg_down', 'avg_up']:
                label.config(text=f"{value:.1f}")
            elif key == 'avg_ping':
                label.config(text=f"{value:.0f}")
            elif key == 'avg_signal':
                label.config(text=f"{value:.0f}")
            elif key == 'events_24h':
                label.config(text=f"{value}")
    
    def update_graphs(self):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        
        # График скорости
        cursor.execute('''
            SELECT timestamp, speed_download, speed_upload 
            FROM network_metrics 
            WHERE speed_download IS NOT NULL
            ORDER BY timestamp DESC LIMIT 100
        ''')
        speed_data = cursor.fetchall()
        speed_data.reverse()
        
        if speed_data:
            timestamps = [datetime.strptime(d[0], '%Y-%m-%d %H:%M:%S') for d in speed_data]
            down = [d[1] or 0 for d in speed_data]
            up = [d[2] or 0 for d in speed_data]
            
            self.speed_ax.clear()
            self.speed_ax.plot(timestamps, down, label='Скачивание', color='#2ecc71', linewidth=2)
            self.speed_ax.plot(timestamps, up, label='Отправка', color='#3498db', linewidth=2)
            self.speed_ax.set_ylabel('Мбит/с')
            self.speed_ax.legend(loc='upper left')
            self.speed_ax.tick_params(axis='x', rotation=45)
            self.speed_figure.tight_layout()
            self.speed_canvas.draw()
        
        # График сигнала
        cursor.execute('''
            SELECT timestamp, signal_quality 
            FROM network_metrics 
            WHERE signal_quality IS NOT NULL
            ORDER BY timestamp DESC LIMIT 100
        ''')
        signal_data = cursor.fetchall()
        signal_data.reverse()
        
        if signal_data:
            timestamps = [datetime.strptime(d[0], '%Y-%m-%d %H:%M:%S') for d in signal_data]
            signals = [d[1] or 0 for d in signal_data]
            
            self.signal_ax.clear()
            self.signal_ax.fill_between(timestamps, signals, alpha=0.3, color='#f39c12')
            self.signal_ax.plot(timestamps, signals, color='#f39c12', linewidth=2)
            self.signal_ax.set_ylabel('Сигнал %')
            self.signal_ax.set_ylim(0, 100)
            self.signal_ax.tick_params(axis='x', rotation=45)
            self.signal_figure.tight_layout()
            self.signal_canvas.draw()
        
        conn.close()
    
    def update_loop(self):
        self.update_metrics()
        self.update_graphs()
        self.after(30000, self.update_loop)

class ConditionsFrame(ttk.Frame):
    """Управление условиями с шаблонами"""
    
    def __init__(self, parent, db: DatabaseManager):
        super().__init__(parent)
        self.db = db
        self.create_widgets()
        self.load_conditions()
    
    def create_widgets(self):
        # Верхняя панель с кнопками
        top_frame = ttk.Frame(self)
        top_frame.pack(fill=tk.X, pady=5, padx=5)
        
        ttk.Button(top_frame, text="➕ Новое условие", command=self.add_condition).pack(side=tk.LEFT, padx=2)
        ttk.Button(top_frame, text="📋 Шаблоны", command=self.show_templates).pack(side=tk.LEFT, padx=2)
        
        # Список условий
        list_frame = ttk.LabelFrame(self, text="Активные условия", padding=5)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=5, padx=5)
        
        columns = ("icon", "name", "condition", "value", "action", "trigger_count", "enabled")
        self.tree = ttk.Treeview(list_frame, columns=columns, show="headings", height=10)
        
        self.tree.heading("icon", text="")
        self.tree.heading("name", text="Название")
        self.tree.heading("condition", text="Условие")
        self.tree.heading("value", text="Порог")
        self.tree.heading("action", text="Действие")
        self.tree.heading("trigger_count", text="Срабатываний")
        self.tree.heading("enabled", text="")
        
        self.tree.column("icon", width=40)
        self.tree.column("name", width=150)
        self.tree.column("condition", width=150)
        self.tree.column("value", width=80)
        self.tree.column("action", width=120)
        self.tree.column("trigger_count", width=80)
        self.tree.column("enabled", width=50)
        
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Кнопки управления
        btn_frame = ttk.Frame(self)
        btn_frame.pack(fill=tk.X, pady=5, padx=5)
        
        ttk.Button(btn_frame, text="✏️ Редактировать", command=self.edit_condition).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🗑️ Удалить", command=self.delete_condition).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🔄 Вкл/Выкл", command=self.toggle_condition).pack(side=tk.LEFT, padx=2)
    
    def load_conditions(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        
        conditions = self.db.get_conditions(enabled_only=False)
        for cond in conditions:
            condition_text = f"{cond['condition_type'].replace('_', ' ')} {cond['operator']}"
            value_text = f"{cond['value']}"
            enabled_text = "✅" if cond['enabled'] else "❌"
            
            self.tree.insert("", tk.END, values=(
                cond['icon'], cond['name'], condition_text, value_text,
                cond['action'], cond['trigger_count'], enabled_text
            ), tags=(cond['id'],))
    
    def show_templates(self):
        dialog = tk.Toplevel(self)
        dialog.title("Шаблоны условий")
        dialog.geometry("600x500")
        
        ttk.Label(dialog, text="Выберите шаблон для добавления:", font=('Arial', 12)).pack(pady=10)
        
        frame = ttk.Frame(dialog)
        frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        for i, template in enumerate(ConditionTemplates.TEMPLATES):
            card = ttk.Frame(frame, relief=tk.RIDGE, borderwidth=1)
            card.grid(row=i//2, column=i%2, padx=5, pady=5, sticky="nsew")
            frame.columnconfigure(i%2, weight=1)
            
            ttk.Label(card, text=f"{template.icon} {template.name}", font=('Arial', 10, 'bold')).pack(pady=(10, 5))
            ttk.Label(card, text=template.description, wraplength=250, font=('Arial', 8)).pack(pady=5)
            ttk.Label(card, text=f"Порог: {template.operator} {template.default_value}", font=('Arial', 9)).pack()
            ttk.Label(card, text=f"Действие: {template.action}", font=('Arial', 9)).pack(pady=(5, 10))
            
            def create_handler(tpl):
                return lambda: self.add_from_template(tpl, dialog)
            
            ttk.Button(card, text="➕ Добавить", command=create_handler(template)).pack(pady=10)
        
        for i in range(2):
            frame.columnconfigure(i, weight=1)
    
    def add_from_template(self, template: ConditionTemplate, dialog: tk.Toplevel):
        condition = {
            'name': template.name,
            'description': template.description,
            'condition_type': template.condition_type,
            'operator': template.operator,
            'value': template.default_value,
            'action': template.action,
            'icon': template.icon,
            'color': template.color
        }
        self.db.add_condition(condition)
        self.load_conditions()
        dialog.destroy()
    
    def add_condition(self):
        dialog = tk.Toplevel(self)
        dialog.title("Новое условие")
        dialog.geometry("450x500")
        
        ttk.Label(dialog, text="Название:", font=('Arial', 10)).pack(pady=(10, 0))
        name_entry = ttk.Entry(dialog, width=40)
        name_entry.pack(pady=5)
        
        ttk.Label(dialog, text="Тип условия:").pack()
        type_combo = ttk.Combobox(dialog, values=[
            "speed_download (Скорость скачивания)",
            "speed_upload (Скорость отправки)",
            "ping_ms (Пинг)",
            "signal_quality (Качество сигнала)",
            "packet_loss (Потеря пакетов)",
            "cpu_percent (Загрузка CPU)",
            "memory_percent (Загрузка памяти)"
        ], width=40)
        type_combo.pack(pady=5)
        
        ttk.Label(dialog, text="Оператор:").pack()
        operator_combo = ttk.Combobox(dialog, values=["<", "<=", "=", ">=", ">"], width=10)
        operator_combo.pack(pady=5)
        
        ttk.Label(dialog, text="Пороговое значение:").pack()
        value_entry = ttk.Entry(dialog, width=15)
        value_entry.pack(pady=5)
        
        ttk.Label(dialog, text="Действие:").pack()
        action_combo = ttk.Combobox(dialog, values=[
            "send_telegram (Отправить в Telegram)",
            "windows_notify (Уведомление Windows)",
            "change_network (Переключить сеть)",
            "log_only (Только в лог)"
        ], width=40)
        action_combo.pack(pady=5)
        
        ttk.Label(dialog, text="Параметр действия (для переключения сети):").pack()
        param_entry = ttk.Entry(dialog, width=30)
        param_entry.pack(pady=5)
        
        def save():
            name = name_entry.get().strip()
            cond_type = type_combo.get().split()[0]
            operator = operator_combo.get()
            value = float(value_entry.get())
            action = action_combo.get().split()[0]
            param = param_entry.get()
            
            if name and cond_type and operator and value:
                condition = {
                    'name': name,
                    'description': '',
                    'condition_type': cond_type,
                    'operator': operator,
                    'value': value,
                    'action': action,
                    'action_param': param,
                    'icon': '⚙️',
                    'color': '#95a5a6'
                }
                self.db.add_condition(condition)
                self.load_conditions()
                dialog.destroy()
        
        ttk.Button(dialog, text="Сохранить", command=save).pack(pady=20)
    
    def edit_condition(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("Выберите условие", "Пожалуйста, выберите условие для редактирования")
            return
        
        condition_id = self.tree.item(selected[0])['tags'][0]
        conditions = self.db.get_conditions(enabled_only=False)
        condition = next((c for c in conditions if c['id'] == condition_id), None)
        
        if not condition:
            return
        
        dialog = tk.Toplevel(self)
        dialog.title("Редактирование условия")
        dialog.geometry("450x500")
        
        ttk.Label(dialog, text="Название:").pack(pady=(10, 0))
        name_entry = ttk.Entry(dialog, width=40)
        name_entry.insert(0, condition['name'])
        name_entry.pack(pady=5)
        
        ttk.Label(dialog, text="Тип условия:").pack()
        type_combo = ttk.Combobox(dialog, values=[
            "speed_download", "speed_upload", "ping_ms", "signal_quality",
            "packet_loss", "cpu_percent", "memory_percent"
        ], width=40)
        type_combo.set(condition['condition_type'])
        type_combo.pack(pady=5)
        
        ttk.Label(dialog, text="Оператор:").pack()
        operator_combo = ttk.Combobox(dialog, values=["<", "<=", "=", ">=", ">"], width=10)
        operator_combo.set(condition['operator'])
        operator_combo.pack(pady=5)
        
        ttk.Label(dialog, text="Пороговое значение:").pack()
        value_entry = ttk.Entry(dialog, width=15)
        value_entry.insert(0, str(condition['value']))
        value_entry.pack(pady=5)
        
        ttk.Label(dialog, text="Действие:").pack()
        action_combo = ttk.Combobox(dialog, values=[
            "send_telegram", "windows_notify", "change_network", "log_only"
        ], width=40)
        action_combo.set(condition['action'])
        action_combo.pack(pady=5)
        
        ttk.Label(dialog, text="Параметр действия:").pack()
        param_entry = ttk.Entry(dialog, width=30)
        if condition.get('action_param'):
            param_entry.insert(0, condition['action_param'])
        param_entry.pack(pady=5)
        
        def save():
            updates = {
                'name': name_entry.get().strip(),
                'condition_type': type_combo.get(),
                'operator': operator_combo.get(),
                'value': float(value_entry.get()),
                'action': action_combo.get(),
                'action_param': param_entry.get()
            }
            self.db.update_condition(condition_id, updates)
            self.load_conditions()
            dialog.destroy()
        
        ttk.Button(dialog, text="Сохранить", command=save).pack(pady=20)
    
    def delete_condition(self):
        selected = self.tree.selection()
        if selected and messagebox.askyesno("Удаление", "Удалить выбранное условие?"):
            condition_id = self.tree.item(selected[0])['tags'][0]
            self.db.delete_condition(condition_id)
            self.load_conditions()
    
    def toggle_condition(self):
        selected = self.tree.selection()
        if selected:
            condition_id = self.tree.item(selected[0])['tags'][0]
            self.db.toggle_condition(condition_id)
            self.load_conditions()

class NetworksFrame(ttk.Frame):
    """Управление Wi-Fi сетями"""
    
    def __init__(self, parent, db: DatabaseManager, network: NetworkManager):
        super().__init__(parent)
        self.db = db
        self.network = network
        self.create_widgets()
        self.load_networks()
        self.update_loop()
    
    def create_widgets(self):
        # Статус
        status_frame = ttk.LabelFrame(self, text="Текущий статус", padding=10)
        status_frame.pack(fill=tk.X, pady=5, padx=5)
        
        self.status_label = ttk.Label(status_frame, text="", font=('Arial', 11))
        self.status_label.pack()
        
        # Список сетей
        list_frame = ttk.LabelFrame(self, text="Доступные Wi-Fi сети", padding=5)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=5, padx=5)
        
        columns = ("ssid", "priority", "success", "enabled")
        self.tree = ttk.Treeview(list_frame, columns=columns, show="headings", height=12)
        
        self.tree.heading("ssid", text="SSID")
        self.tree.heading("priority", text="Приоритет")
        self.tree.heading("success", text="Успешных подключений")
        self.tree.heading("enabled", text="Активна")
        
        self.tree.column("ssid", width=250)
        self.tree.column("priority", width=80)
        self.tree.column("success", width=120)
        self.tree.column("enabled", width=80)
        
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Кнопки
        btn_frame = ttk.Frame(self)
        btn_frame.pack(fill=tk.X, pady=5, padx=5)
        
        ttk.Button(btn_frame, text="🔄 Синхронизировать", command=self.sync_networks).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="➕ Добавить", command=self.add_network).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🗑️ Удалить", command=self.remove_network).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="⭐ Приоритет", command=self.set_priority).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🔌 Подключиться", command=self.connect_selected).pack(side=tk.LEFT, padx=2)
    
    def load_networks(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        
        networks = self.db.get_all_networks()
        for net in networks:
            enabled_text = "✅" if net[3] else "❌"
            self.tree.insert("", tk.END, values=(net[0], net[1], net[2], enabled_text), tags=(net[0],))
    
    def update_loop(self):
        current = self.network.get_current_wifi()
        internet = self.network.has_internet()
        
        status_icon = "🟢" if internet else "🔴"
        status_text = f"{status_icon} Текущая сеть: {current or 'Нет подключения'}"
        status_text += f" | Интернет: {'есть' if internet else 'нет'}"
        
        self.status_label.config(text=status_text)
        self.after(2000, self.update_loop)
    
    def sync_networks(self):
        def sync():
            windows_nets = self.network.get_windows_networks()
            added = self.db.sync_with_windows(windows_nets)
            self.load_networks()
            messagebox.showinfo("Синхронизация", f"Добавлено {added} новых сетей")
        
        threading.Thread(target=sync, daemon=True).start()
    
    def add_network(self):
        dialog = tk.Toplevel(self)
        dialog.title("Добавить сеть")
        dialog.geometry("300x180")
        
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
                self.load_networks()
                dialog.destroy()
        
        ttk.Button(dialog, text="Добавить", command=save).pack(pady=10)
    
    def remove_network(self):
        selected = self.tree.selection()
        if selected and messagebox.askyesno("Удаление", "Удалить выбранную сеть?"):
            ssid = self.tree.item(selected[0])['tags'][0]
            self.db.remove_network(ssid)
            self.load_networks()
    
    def set_priority(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("Выберите сеть", "Пожалуйста, выберите сеть")
            return
        
        ssid = self.tree.item(selected[0])['tags'][0]
        dialog = tk.Toplevel(self)
        dialog.title("Приоритет")
        dialog.geometry("250x120")
        
        ttk.Label(dialog, text=f"Приоритет для {ssid}:").pack(pady=10)
        priority_entry = ttk.Entry(dialog, width=10)
        priority_entry.pack()
        
        def save():
            priority = int(priority_entry.get() or "0")
            self.db.update_priority(ssid, priority)
            self.load_networks()
            dialog.destroy()
        
        ttk.Button(dialog, text="Сохранить", command=save).pack(pady=10)
    
    def connect_selected(self):
        selected = self.tree.selection()
        if selected:
            ssid = self.tree.item(selected[0])['tags'][0]
            if self.network.connect_to_wifi(ssid):
                messagebox.showinfo("Подключение", f"Подключение к {ssid}")
            else:
                messagebox.showerror("Ошибка", f"Не удалось подключиться к {ssid}")

class LogFrame(ttk.Frame):
    """Лог событий"""
    
    def __init__(self, parent, db: DatabaseManager):
        super().__init__(parent)
        self.db = db
        self.create_widgets()
        self.update_loop()
    
    def create_widgets(self):
        # Фильтры
        filter_frame = ttk.Frame(self)
        filter_frame.pack(fill=tk.X, pady=5, padx=5)
        
        ttk.Label(filter_frame, text="Фильтр:").pack(side=tk.LEFT)
        self.filter_var = tk.StringVar(value="all")
        ttk.Radiobutton(filter_frame, text="Все", variable=self.filter_var, value="all", command=self.update_log).pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(filter_frame, text="Ошибки", variable=self.filter_var, value="error", command=self.update_log).pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(filter_frame, text="Предупреждения", variable=self.filter_var, value="warning", command=self.update_log).pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(filter_frame, text="Успехи", variable=self.filter_var, value="success", command=self.update_log).pack(side=tk.LEFT, padx=5)
        
        ttk.Button(filter_frame, text="Очистить", command=self.clear_log).pack(side=tk.RIGHT, padx=5)
        
        # Текст лога
        self.log_text = scrolledtext.ScrolledText(self, font=('Consolas', 9))
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Настройка цветов
        self.log_text.tag_config('error', foreground='red')
        self.log_text.tag_config('warning', foreground='orange')
        self.log_text.tag_config('success', foreground='green')
        self.log_text.tag_config('info', foreground='white')
    
    def add_log(self, message: str, level: str = 'info'):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n", level)
        self.log_text.see(tk.END)
    
    def update_log(self):
        # Здесь можно загружать логи из БД
        pass
    
    def clear_log(self):
        self.log_text.delete(1.0, tk.END)

class NetworkWatcherPro:
    """Главное приложение"""
    
    def __init__(self):
        self.db = DatabaseManager()
        self.network = NetworkManager(self.db)
        self.message_queue = MessageQueue(QUEUE_FILE)
        
        # Создаём главное окно
        self.root = tk.Tk()
        self.root.title("Network Watcher Pro v3.0")
        self.root.geometry("1000x750")
        self.root.minsize(900, 650)
        
        # Устанавливаем иконку
        try:
            self.root.iconbitmap(default=os.path.join(os.path.dirname(__file__), "icon.ico"))
        except:
            pass
        
        # Обработчик закрытия
        self.root.protocol('WM_DELETE_WINDOW', self.hide_window)
        
        # Создаём трей
        self.create_tray()
        
        # Создаём интерфейс
        self.create_ui()
        
        # Запускаем компоненты
        self.metrics_collector = MetricsCollector(self.db, self.network)
        self.metrics_collector.start()
        
        self.condition_engine = ConditionEngine(self.db, self.network, self.message_queue, self.on_trigger)
        self.condition_engine.start()
        
        # Запускаем обработку очереди
        self.start_queue_processor()
        
        # Добавляем тестовое сообщение в лог
        self.add_log("🚀 Network Watcher Pro v3.0 запущен", "success")
        self.add_log(f"📡 Доступно Wi-Fi сетей: {len(self.db.get_all_networks())}", "info")
    
    def create_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
            
            size = 64
            image = Image.new('RGB', (size, size), '#2ecc71')
            draw = ImageDraw.Draw(image)
            draw.ellipse([8, 8, size-8, size-8], fill='#27ae60')
            draw.rectangle([size//2-8, size//2-4, size//2+8, size//2+4], fill='white')
            draw.rectangle([size//2-4, size//2-8, size//2+4, size//2+8], fill='white')
            
            menu = pystray.Menu(
                pystray.MenuItem('📊 Показать окно', self.show_window),
                pystray.MenuItem('📡 Статус', self.show_status),
                pystray.MenuItem('🔄 Синхронизировать', self.sync_networks),
                pystray.MenuItem('Разделитель', None),
                pystray.MenuItem('❌ Выход', self.quit_app)
            )
            
            self.tray_icon = pystray.Icon("network_watcher", image, "Network Watcher Pro", menu)
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
        except:
            pass
    
    def create_ui(self):
        # Создаём вкладки
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Вкладка Дашборд
        self.dashboard = DashboardFrame(self.notebook, self.db)
        self.notebook.add(self.dashboard, text="📊 Дашборд")
        
        # Вкладка Сети
        self.networks_frame = NetworksFrame(self.notebook, self.db, self.network)
        self.notebook.add(self.networks_frame, text="📡 Wi-Fi сети")
        
        # Вкладка Условия
        self.conditions_frame = ConditionsFrame(self.notebook, self.db)
        self.notebook.add(self.conditions_frame, text="⚙️ Конструктор условий")
        
        # Вкладка Лог
        self.log_frame = LogFrame(self.notebook, self.db)
        self.notebook.add(self.log_frame, text="📝 Лог событий")
    
    def add_log(self, message: str, level: str = 'info'):
        """Добавляет сообщение в лог"""
        self.log_frame.add_log(message, level)
        self.db.add_event("log", message, severity=level)
    
    def on_trigger(self, trigger_type: str, message: str):
        """Обработчик срабатывания условий"""
        if trigger_type == "log":
            self.add_log(message, "warning")
        elif trigger_type == "notification":
            self.show_notification("Условие сработало", message)
    
    def show_notification(self, title: str, message: str):
        try:
            from win10toast import ToastNotifier
            toaster = ToastNotifier()
            toaster.show_toast(title, message, duration=5, threaded=True)
        except:
            pass
    
    def show_status(self, icon=None, item=None):
        current = self.network.get_current_wifi()
        internet = "есть" if self.network.has_internet() else "нет"
        self.show_notification("Network Watcher Pro", f"Сеть: {current}\nИнтернет: {internet}")
    
    def sync_networks(self, icon=None, item=None):
        windows_nets = self.network.get_windows_networks()
        added = self.db.sync_with_windows(windows_nets)
        self.networks_frame.load_networks()
        self.add_log(f"🔄 Синхронизация: добавлено {added} сетей", "success")
    
    def show_window(self, icon=None, item=None):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
    
    def hide_window(self):
        self.root.withdraw()
        self.show_notification("Network Watcher Pro", "Программа свернута в трей")
    
    def start_queue_processor(self):
        def process():
            last_send = 0
            while True:
                time.sleep(10)
                if self.network.has_internet() and self.message_queue.size() > 0:
                    if time.time() - last_send > 60:
                        messages = self.message_queue.get_all_messages()
                        if messages:
                            combined = "📦 **НАКОПЛЕННЫЕ СОБЫТИЯ**\n\n" + "\n---\n".join(messages[-10:])
                            try:
                                url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
                                requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": combined[:4000]}, timeout=5)
                                self.message_queue.clear()
                                self.add_log(f"📤 Отправлено {len(messages)} сообщений в Telegram", "success")
                                last_send = time.time()
                            except Exception as e:
                                self.add_log(f"❌ Ошибка отправки: {e}", "error")
        
        threading.Thread(target=process, daemon=True).start()
    
    def quit_app(self, icon=None, item=None):
        if messagebox.askyesno("Выход", "Закрыть программу?"):
            self.metrics_collector.running = False
            self.condition_engine.running = False
            self.root.quit()
            self.root.destroy()
            os._exit(0)
    
    def run(self):
        self.root.mainloop()

if __name__ == "__main__":
    # Установка зависимостей
    deps = ["psutil", "speedtest-cli", "matplotlib", "pystray", "pillow"]
    for dep in deps:
        try:
            __import__(dep.replace("-", "_"))
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", dep, "--quiet"])
    
    app = NetworkWatcherPro()
    app.run()
