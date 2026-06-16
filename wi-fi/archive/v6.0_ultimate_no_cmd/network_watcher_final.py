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
from tkinter import ttk, scrolledtext, messagebox, filedialog
from datetime import datetime, timedelta
import psutil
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

# Адаптивные интервалы (сек)
INTERVALS = [10, 20, 30, 60, 120, 300, 600, 900, 1800]
INTERVAL_NAMES = ["10 сек", "20 сек", "30 сек", "1 мин", "2 мин", "5 мин", "10 мин", "15 мин", "30 мин"]
STABLE_TIME_REQUIRED = 180
SYNC_INTERVAL = 86400
# ================================

# Настройка логирования
os.makedirs(LOG_DIR, exist_ok=True)
log_file = os.path.join(LOG_DIR, "network_watcher.log")
logger = logging.getLogger("NetworkWatcher")
logger.setLevel(logging.INFO)
handler = RotatingFileHandler(log_file, maxBytes=10*1024*1024, backupCount=3, encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)

# Отдельный лог для переключений
switch_log_file = os.path.join(LOG_DIR, "switches.log")
switch_logger = logging.getLogger("SwitchLogger")
switch_logger.setLevel(logging.INFO)
switch_handler = RotatingFileHandler(switch_log_file, maxBytes=5*1024*1024, backupCount=2, encoding='utf-8')
switch_handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
switch_logger.addHandler(switch_handler)

# Скрытое выполнение команд (БЕЗ ОКНА CMD)
def run_hidden(cmd, timeout=5):
    """Выполняет команду полностью скрыто, без окна CMD"""
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags = subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        
        result = subprocess.run(
            cmd, 
            capture_output=True, 
            text=True, 
            encoding='cp866',
            timeout=timeout,
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        return result.stdout
    except:
        return ""

class Database:
    def __init__(self):
        self.init_all()
    
    def init_all(self):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS wifi_networks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ssid TEXT UNIQUE,
                priority INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                fail_count INTEGER DEFAULT 0,
                is_enabled INTEGER DEFAULT 1,
                last_connected TIMESTAMP,
                added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        conn.commit()
        conn.close()
        
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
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
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS system_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                cpu_percent REAL,
                memory_percent REAL,
                disk_usage REAL
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS switch_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                from_ssid TEXT,
                to_ssid TEXT,
                reason TEXT,
                duration_seconds INTEGER,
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
                trigger_count INTEGER DEFAULT 0
            )
        ''')
        conn.commit()
        conn.close()
        self.init_conditions()
    
    def init_conditions(self):
        templates = [
            ("🐌 Низкая скорость", "speed_download", "<", 10, "telegram"),
            ("⚠️ Высокий пинг", "ping_ms", ">", 100, "notify"),
            ("📡 Слабый сигнал", "signal_quality", "<", 30, "notify"),
            ("🔥 Высокая нагрузка CPU", "cpu_percent", ">", 80, "notify"),
        ]
        
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM conditions")
        if cursor.fetchone()[0] == 0:
            for name, ctype, op, val, action in templates:
                cursor.execute('''
                    INSERT INTO conditions (name, condition_type, operator, value, action)
                    VALUES (?, ?, ?, ?, ?)
                ''', (name, ctype, op, val, action))
        conn.commit()
        conn.close()
    
    def get_networks(self):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('SELECT ssid, priority, success_count, is_enabled FROM wifi_networks ORDER BY priority DESC')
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
            cursor.execute('UPDATE wifi_networks SET success_count = success_count + 1, last_connected = CURRENT_TIMESTAMP WHERE ssid = ?', (ssid,))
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
    
    def add_switch_history(self, from_ssid, to_ssid, reason, duration, success):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO switch_history (from_ssid, to_ssid, reason, duration_seconds, success)
            VALUES (?, ?, ?, ?, ?)
        ''', (from_ssid, to_ssid, reason, duration, success))
        conn.commit()
        conn.close()
        switch_logger.info(f"Переключение: {from_ssid} -> {to_ssid} | Длит: {duration}с | Успех: {success}")
    
    def get_switch_history(self, limit=100):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT timestamp, from_ssid, to_ssid, reason, duration_seconds, success
            FROM switch_history ORDER BY timestamp DESC LIMIT ?
        ''', (limit,))
        result = cursor.fetchall()
        conn.close()
        return result
    
    def get_stats_for_period(self, days=1):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT 
                AVG(speed_download) as avg_down,
                AVG(speed_upload) as avg_up,
                AVG(ping_ms) as avg_ping,
                AVG(signal_quality) as avg_signal,
                COUNT(*) as samples
            FROM network_metrics 
            WHERE timestamp > datetime('now', '-' || ? || ' days')
        ''', (days,))
        result = cursor.fetchone()
        conn.close()
        return {
            'avg_download': result[0] or 0,
            'avg_upload': result[1] or 0,
            'avg_ping': result[2] or 0,
            'avg_signal': result[3] or 0,
            'samples': result[4] or 0
        }
    
    def get_uptime_stats(self):
        conn = sqlite3.connect(STATS_DB)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM switch_history")
        total_switches = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM switch_history WHERE success = 1")
        success_switches = cursor.fetchone()[0]
        conn.close()
        return {'total_switches': total_switches, 'success_switches': success_switches}

class MessageQueue:
    def __init__(self, queue_file):
        self.queue_file = queue_file
        self.queue = deque(maxlen=200)
        self.lock = threading.Lock()
        self.load()
    
    def load(self):
        try:
            if os.path.exists(self.queue_file):
                with open(self.queue_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.queue = deque(data.get('messages', []), maxlen=200)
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
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.queue.append(f"[{timestamp}]\n{message}")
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
        combined = "📦 **НАКОПЛЕННЫЕ СОБЫТИЯ**\n\n" + "\n---\n".join(messages[-10:])
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
            response = requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": combined[:4000]}, timeout=10)
            if response.status_code == 200:
                sent = len(messages)
                self.queue.clear()
                self.save()
                return sent
        except:
            pass
        return 0
    
    def size(self):
        return len(self.queue)

class NetworkManager:
    def __init__(self, db):
        self.db = db
        self.start_time = datetime.now()
        self.no_internet_start = None
        self.current_network = None
    
    def get_windows_networks(self):
        output = run_hidden(["netsh", "wlan", "show", "profiles"])
        networks = []
        for line in output.split('\n'):
            if ':' in line and ('Все профили пользователей' in line or 'All User Profile' in line):
                ssid = line.split(':')[-1].strip()
                if ssid and ssid not in networks:
                    networks.append(ssid)
        return networks
    
    def get_current_wifi(self):
        output = run_hidden(["netsh", "wlan", "show", "interfaces"])
        for line in output.split('\n'):
            if 'SSID' in line and ':' in line:
                ssid = line.split(':')[-1].strip()
                if ssid and ssid != '':
                    self.current_network = ssid
                    return ssid
        return None
    
    def get_signal_quality(self):
        output = run_hidden(["netsh", "wlan", "show", "interfaces"])
        for line in output.split('\n'):
            if 'Signal' in line and ':' in line:
                signal = line.split(':')[-1].strip().replace('%', '')
                try:
                    return int(signal)
                except:
                    pass
        return None
    
    def get_ip_address(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except:
            return None
    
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
            
            subprocess.run(
                f'netsh wlan connect name="{ssid}"',
                shell=True, capture_output=True, timeout=5,
                startupinfo=startupinfo,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            time.sleep(2)
            return self.get_current_wifi() == ssid
        except:
            return False
    
    def get_uptime_string(self):
        seconds = int((datetime.now() - self.start_time).total_seconds())
        days = seconds // 86400
        hours = (seconds % 86400) // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        parts = []
        if days > 0: parts.append(f"{days}д")
        if hours > 0: parts.append(f"{hours}ч")
        if minutes > 0: parts.append(f"{minutes}м")
        parts.append(f"{secs}с")
        return " ".join(parts)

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
        
        # Создаём окно (скрытое)
        self.root = tk.Tk()
        self.root.title("Network Watcher Ultimate")
        self.root.geometry("900x650")
        self.root.minsize(800, 600)
        
        # Скрываем окно при запуске
        self.root.protocol('WM_DELETE_WINDOW', self.hide_window)
        self.root.withdraw()
        
        # Создаём трей
        self.create_tray()
        
        # Создаём интерфейс
        self.create_ui()
        
        # Запускаем компоненты
        self.start_all()
        
        # Добавляем в автозагрузку
        self.add_to_startup()
        
        # Логируем запуск
        logger.info("=== Network Watcher Ultimate ЗАПУЩЕН ===")
        self.add_log("🚀 Программа запущена", "success")
    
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
                winreg.SetValueEx(key, "NetworkWatcherUltimate", 0, winreg.REG_SZ, vbs_path)
            
            logger.info("Добавлено в автозагрузку")
        except Exception as e:
            logger.error(f"Ошибка автозагрузки: {e}")
    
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
                pystray.MenuItem('📡 Текущий статус', self.show_status),
                pystray.MenuItem('🔄 Синхронизировать сети', self.sync_now),
                pystray.MenuItem('Разделитель', None),
                pystray.MenuItem('❌ Выход', self.quit_app)
            )
            
            self.tray_icon = pystray.Icon("network_watcher", image, "Network Watcher Ultimate", menu)
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
        except Exception as e:
            logger.error(f"Ошибка создания трея: {e}")
    
    def create_ui(self):
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Вкладка Статус
        self.create_status_tab(notebook)
        
        # Вкладка Сети
        self.create_networks_tab(notebook)
        
        # Вкладка История
        self.create_history_tab(notebook)
        
        # Вкладка Лог
        self.create_log_tab(notebook)
    
    def create_status_tab(self, notebook):
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="📊 Статус")
        
        status_frame = ttk.Frame(tab)
        status_frame.pack(fill=tk.X, pady=10, padx=10)
        
        self.status_labels = {}
        items = [
            ("🌐 Текущая сеть", "network", ""),
            ("📶 Сигнал", "signal", "%"),
            ("🌍 Интернет", "internet", ""),
            ("🔄 Переключений", "switches", ""),
            ("📅 Время работы", "uptime", ""),
            ("📦 Очередь", "queue", "")
        ]
        
        for i, (title, key, unit) in enumerate(items):
            frame = ttk.Frame(status_frame, relief=tk.RIDGE, borderwidth=1)
            frame.grid(row=i//3, column=i%3, padx=5, pady=5, sticky="nsew")
            status_frame.columnconfigure(i%3, weight=1)
            ttk.Label(frame, text=title, font=('Arial', 9)).pack(pady=(5, 0))
            self.status_labels[key] = ttk.Label(frame, text="--", font=('Arial', 14, 'bold'))
            self.status_labels[key].pack()
            ttk.Label(frame, text=unit, font=('Arial', 8)).pack(pady=(0, 5))
        
        stats_frame = ttk.LabelFrame(tab, text="📈 Статистика за 24 часа", padding=10)
        stats_frame.pack(fill=tk.BOTH, expand=True, pady=10, padx=10)
        self.stats_text = tk.Text(stats_frame, height=8, font=('Consolas', 10))
        self.stats_text.pack(fill=tk.BOTH, expand=True)
    
    def create_networks_tab(self, notebook):
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="📡 Wi-Fi сети")
        
        columns = ("ssid", "priority", "success", "enabled")
        self.networks_tree = ttk.Treeview(tab, columns=columns, show="headings", height=12)
        self.networks_tree.heading("ssid", text="SSID")
        self.networks_tree.heading("priority", text="Приоритет")
        self.networks_tree.heading("success", text="Успехов")
        self.networks_tree.heading("enabled", text="Активна")
        self.networks_tree.column("ssid", width=250)
        self.networks_tree.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(btn_frame, text="➕ Добавить", command=self.add_network).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🗑 Удалить", command=self.remove_network).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="⭐ Приоритет", command=self.set_priority).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="🔄 Синхронизация", command=self.sync_now).pack(side=tk.LEFT, padx=2)
        
        self.update_networks()
    
    def create_history_tab(self, notebook):
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="📜 История")
        
        columns = ("time", "from", "to", "duration", "success")
        self.history_tree = ttk.Treeview(tab, columns=columns, show="headings", height=15)
        self.history_tree.heading("time", text="Время")
        self.history_tree.heading("from", text="Откуда")
        self.history_tree.heading("to", text="Куда")
        self.history_tree.heading("duration", text="Длит.")
        self.history_tree.heading("success", text="Успех")
        self.history_tree.column("time", width=150)
        self.history_tree.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(btn_frame, text="🔄 Обновить", command=self.update_history).pack(side=tk.LEFT)
        
        self.update_history()
    
    def create_log_tab(self, notebook):
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="📝 Лог")
        
        self.log_text = scrolledtext.ScrolledText(tab, font=('Consolas', 9))
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.log_text.tag_config('error', foreground='#e74c3c')
        self.log_text.tag_config('success', foreground='#2ecc71')
        self.log_text.tag_config('info', foreground='#3498db')
    
    def add_log(self, message, level="info"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n", level)
        self.log_text.see(tk.END)
        logger.info(message)
    
    def update_networks(self):
        for item in self.networks_tree.get_children():
            self.networks_tree.delete(item)
        for net in self.db.get_networks():
            enabled = "✅" if net[3] else "❌"
            self.networks_tree.insert("", tk.END, values=(net[0], net[1], net[2], enabled))
    
    def update_history(self):
        for item in self.history_tree.get_children():
            self.history_tree.delete(item)
        for h in self.db.get_switch_history(100):
            success = "✅" if h[5] else "❌"
            self.history_tree.insert("", 0, values=(h[0][:16], h[1] or "-", h[2] or "-", f"{h[4]}с", success))
    
    def update_dashboard(self):
        current = self.network.get_current_wifi() or "Нет"
        signal = self.network.get_signal_quality() or 0
        internet = "✅ Есть" if self.network.has_internet() else "❌ Нет"
        uptime = self.network.get_uptime_string()
        queue = self.queue.size()
        stats = self.db.get_uptime_stats()
        
        self.status_labels['network'].config(text=current[:30])
        self.status_labels['signal'].config(text=f"{signal}%")
        self.status_labels['internet'].config(text=internet)
        self.status_labels['switches'].config(text=str(stats['total_switches']))
        self.status_labels['uptime'].config(text=uptime)
        self.status_labels['queue'].config(text=str(queue))
        
        day_stats = self.db.get_stats_for_period(1)
        stats_text = f"""
╔════════════════════════════════════════════════════════════╗
║                    СТАТИСТИКА ЗА 24 ЧАСА                   ║
╠════════════════════════════════════════════════════════════╣
║  📥 Средняя скорость:     {day_stats['avg_download']:.1f} Мбит/с                    ║
║  ⏱  Средний пинг:         {day_stats['avg_ping']:.0f} мс                            ║
║  📶 Средний сигнал:       {day_stats['avg_signal']:.0f}%                             ║
║  📊 Замеров:              {day_stats['samples']}                                     ║
╚════════════════════════════════════════════════════════════╝
"""
        self.stats_text.delete(1.0, tk.END)
        self.stats_text.insert(1.0, stats_text)
    
    def try_switch_network(self):
        if self.switch_in_progress:
            return False
        
        self.switch_in_progress = True
        try:
            networks = self.db.get_networks()
            current = self.network.get_current_wifi()
            start_time = time.time()
            
            for net in networks:
                ssid, priority, _, _ = net
                if ssid == current:
                    continue
                
                if self.network.connect_to_wifi(ssid):
                    time.sleep(2)
                    if self.network.has_internet():
                        duration = int(time.time() - start_time)
                        self.add_log(f"✅ Переключился на {ssid} (за {duration}с)", "success")
                        self.db.add_switch_history(current, ssid, "Потеря интернета", duration, 1)
                        self.db.update_success(ssid, True)
                        self.queue.add(f"🔄 Автопереключение\n❌ Было: {current}\n✅ Стало: {ssid}\n⏱ Время: {duration}с")
                        self.update_history()
                        self.switch_in_progress = False
                        return True
                    else:
                        self.db.update_success(ssid, False)
            self.switch_in_progress = False
            return False
        except:
            self.switch_in_progress = False
            return False
    
    def monitor_loop(self):
        last_sync = 0
        
        while self.running and self.monitoring:
            try:
                now = time.time()
                
                if now - last_sync >= SYNC_INTERVAL:
                    windows_nets = self.network.get_windows_networks()
                    added = self.db.sync_with_windows(windows_nets)
                    if added > 0:
                        self.add_log(f"🔄 Добавлено {added} сетей", "info")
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
                            self.add_log(f"📤 Отправлено {sent} сообщений", "success")
                    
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
                            self.current_interval = 0
                            self.add_log("✅ Сеть переключена", "success")
                
                time.sleep(INTERVALS[self.current_interval])
                
            except Exception as e:
                self.add_log(f"❌ Ошибка: {e}", "error")
                time.sleep(10)
    
    def start_all(self):
        threading.Thread(target=self.monitor_loop, daemon=True).start()
        self.update_loop()
        logger.info("Все компоненты запущены")
        self.add_log("🟢 Мониторинг запущен", "success")
    
    def update_loop(self):
        if self.running:
            self.update_dashboard()
            self.root.after(3000, self.update_loop)
    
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
        
        ttk.Button(dialog, text="Сохранить", command=save).pack(pady=10)
    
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
            messagebox.showwarning("Выберите сеть", "Пожалуйста, выберите сеть")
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
            self.add_log(f"⭐ Приоритет {ssid} = {priority}", "info")
            dialog.destroy()
        
        ttk.Button(dialog, text="Сохранить", command=save).pack(pady=10)
    
    def sync_now(self):
        def sync():
            self.add_log("🔄 Синхронизация...", "info")
            windows_nets = self.network.get_windows_networks()
            added = self.db.sync_with_windows(windows_nets)
            self.update_networks()
            self.add_log(f"✅ Добавлено {added} сетей", "success")
        
        threading.Thread(target=sync, daemon=True).start()
    
    def show_status(self, icon=None, item=None):
        current = self.network.get_current_wifi() or "Нет"
        internet = "есть" if self.network.has_internet() else "нет"
        signal = self.network.get_signal_quality() or 0
        try:
            from win10toast import ToastNotifier
            toaster = ToastNotifier()
            toaster.show_toast("Network Watcher", f"🌐 {current}\n🌍 Интернет: {internet}\n📶 Сигнал: {signal}%", duration=3)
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
            self.monitoring = False
            if hasattr(self, 'tray_icon'):
                self.tray_icon.stop()
            self.root.quit()
            self.root.destroy()
            os._exit(0)
    
    def run(self):
        self.root.mainloop()

if __name__ == "__main__":
    deps = ["psutil", "pystray", "pillow", "requests"]
    for dep in deps:
        try:
            __import__(dep.replace("-", "_"))
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", dep, "--quiet"], capture_output=True)
    
    app = NetworkWatcherApp()
    app.run()
