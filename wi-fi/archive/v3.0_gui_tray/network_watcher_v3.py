import tkinter as tk
from tkinter import ttk
import threading
import subprocess
import time
import requests

class NetworkWatcherGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Network Watcher V3.0")
        self.root.geometry("400x300")
        
        self.label = ttk.Label(self.root, text="Статус: Проверка...", font=('Arial', 14))
        self.label.pack(pady=50)
        
        self.update_status()
        self.root.mainloop()
    
    def update_status(self):
        # Здесь логика проверки
        self.label.config(text="Статус: Мониторинг...")
        self.root.after(3000, self.update_status)

if __name__ == "__main__":
    app = NetworkWatcherGUI()
