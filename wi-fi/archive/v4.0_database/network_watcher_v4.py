import sqlite3
import tkinter as tk
from tkinter import ttk

# Инициализация БД
conn = sqlite3.connect("wifi_networks.db")
cursor = conn.cursor()
cursor.execute("CREATE TABLE IF NOT EXISTS networks (ssid TEXT PRIMARY KEY, priority INTEGER)")
conn.commit()
conn.close()

class NetworkWatcherDB:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Network Watcher V4.0")
        self.root.geometry("500x400")
        
        # Список сетей
        self.tree = ttk.Treeview(self.root, columns=("ssid", "priority"), show="headings")
        self.tree.heading("ssid", text="SSID")
        self.tree.heading("priority", text="Приоритет")
        self.tree.pack(fill=tk.BOTH, expand=True)
        
        self.root.mainloop()

if __name__ == "__main__":
    app = NetworkWatcherDB()
