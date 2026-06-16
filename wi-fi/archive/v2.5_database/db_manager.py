import sqlite3
import json
import os

DB_PATH = "C:\\project\\wi-fi\\wifi_networks.db"

def show_networks():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT ssid, priority, success_count, fail_count, is_enabled FROM wifi_networks ORDER BY priority DESC")
    networks = cursor.fetchall()
    conn.close()
    
    print("\n" + "="*60)
    print("Wi-Fi Networks Database")
    print("="*60)
    for net in networks:
        status = "✅" if net[4] else "❌"
        print(f"{status} {net[0]} | Приоритет: {net[1]} | Успехов: {net[2]} | Ошибок: {net[3]}")
    print("="*60)

def add_network(ssid, priority=0):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT OR REPLACE INTO wifi_networks (ssid, priority, notes) VALUES (?, ?, ?)",
                      (ssid, priority, "Добавлено вручную"))
        conn.commit()
        print(f"✅ Сеть {ssid} добавлена с приоритетом {priority}")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
    finally:
        conn.close()

def set_priority(ssid, priority):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE wifi_networks SET priority = ? WHERE ssid = ?", (priority, ssid))
    conn.commit()
    conn.close()
    print(f"✅ Приоритет {ssid} установлен на {priority}")

def remove_network(ssid):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM wifi_networks WHERE ssid = ?", (ssid,))
    conn.commit()
    conn.close()
    print(f"✅ Сеть {ssid} удалена")

def show_stats():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute("SELECT COUNT(*) FROM wifi_networks")
    total = cursor.fetchone()[0]
    
    cursor.execute("SELECT SUM(success_count) FROM wifi_networks")
    success = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT SUM(fail_count) FROM wifi_networks")
    fails = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT COUNT(*) FROM connection_history WHERE date(timestamp) = date('now')")
    today_switches = cursor.fetchone()[0]
    
    conn.close()
    
    print("\n" + "="*60)
    print("STATISTICS")
    print("="*60)
    print(f"Всего сетей в БД: {total}")
    print(f"Всего успешных подключений: {success}")
    print(f"Всего неудачных: {fails}")
    print(f"Переключений сегодня: {today_switches}")
    print("="*60)

if __name__ == "__main__":
    while True:
        print("\n" + "="*60)
        print("Wi-Fi Database Manager")
        print("="*60)
        print("1. Показать все сети")
        print("2. Добавить сеть вручную")
        print("3. Установить приоритет сети")
        print("4. Удалить сеть")
        print("5. Показать статистику")
        print("6. Выйти")
        
        choice = input("\nВыберите действие (1-6): ")
        
        if choice == "1":
            show_networks()
        elif choice == "2":
            ssid = input("Введите имя сети (SSID): ")
            priority = int(input("Приоритет (0-100, чем выше тем важнее): ") or "0")
            add_network(ssid, priority)
        elif choice == "3":
            ssid = input("Введите имя сети: ")
            priority = int(input("Новый приоритет: "))
            set_priority(ssid, priority)
        elif choice == "4":
            ssid = input("Введите имя сети для удаления: ")
            remove_network(ssid)
        elif choice == "5":
            show_stats()
        elif choice == "6":
            break
