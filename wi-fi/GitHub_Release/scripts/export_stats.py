import sqlite3
import pandas as pd
import os
from datetime import datetime, timedelta
import sys

DB_PATH = r"C:\project\wi-fi\statistics.db"
WIFI_DB_PATH = r"C:\project\wi-fi\wifi_networks.db"
OUTPUT_DIR = os.path.expanduser("~/Desktop")

def get_period_dates(period):
    now = datetime.now()
    if period == "day":
        return now - timedelta(days=1)
    elif period == "week":
        return now - timedelta(weeks=1)
    elif period == "month":
        return now - timedelta(days=30)
    elif period == "year":
        return now - timedelta(days=365)
    else:
        return datetime(2000, 1, 1)

def export_to_excel(period):
    print("\n" + "="*60)
    print("     NEURAL_ARCHITECT_PREMIUM++ v8.3 - ЭКСПОРТ СТАТИСТИКИ")
    print("="*60)
    
    start_date = get_period_dates(period)
    end_date = datetime.now()
    
    print(f"\nПериод: {period}")
    print(f"   с {start_date.strftime('%Y-%m-%d %H:%M:%S')} по {end_date.strftime('%Y-%m-%d %H:%M:%S')}")
    
    conn = sqlite3.connect(DB_PATH)
    
    # История переключений
    query = f"""
    SELECT 
        datetime(timestamp) as Время,
        ifnull(from_ssid, '-') as Было,
        ifnull(to_ssid, '-') as Стало,
        duration as Длительность_сек,
        CASE WHEN success = 1 THEN 'Успех' ELSE 'Неудача' END as Результат
    FROM switch_history 
    WHERE timestamp >= '{start_date.strftime('%Y-%m-%d %H:%M:%S')}'
    ORDER BY timestamp DESC
    """
    
    try:
        history_df = pd.read_sql_query(query, conn)
        print(f"История переключений: {len(history_df)} записей")
    except Exception as e:
        history_df = pd.DataFrame()
        print(f"Нет данных по переключениям: {e}")
    
    # Триггеры
    query = """
    SELECT 
        icon as Иконка,
        name as Название,
        condition_type as Тип,
        operator as Оператор,
        value as Значение,
        action as Действие,
        trigger_count as Срабатываний,
        CASE WHEN enabled = 1 THEN 'Вкл' ELSE 'Выкл' END as Статус
    FROM conditions
    ORDER BY trigger_count DESC
    """
    
    try:
        triggers_df = pd.read_sql_query(query, conn)
        print(f"Триггеры: {len(triggers_df)} записей")
    except Exception as e:
        triggers_df = pd.DataFrame()
        print(f"Нет данных по триггерам: {e}")
    
    conn.close()
    
    # Ежедневная статистика
    if not history_df.empty:
        history_df['Дата'] = pd.to_datetime(history_df['Время']).dt.date
        daily_stats = history_df.groupby('Дата').agg(
            Переключений=('Результат', 'count'),
            Успешных=('Результат', lambda x: (x == 'Успех').sum()),
            Неудачных=('Результат', lambda x: (x == 'Неудача').sum())
        ).reset_index()
        daily_stats['Успешность'] = (daily_stats['Успешных'] / daily_stats['Переключений'] * 100).round(1)
        print(f"Ежедневная статистика: {len(daily_stats)} дней")
    else:
        daily_stats = pd.DataFrame()
    
    # Wi-Fi сети
    try:
        wifi_conn = sqlite3.connect(WIFI_DB_PATH)
        wifi_df = pd.read_sql_query("SELECT ssid as SSID, priority as Приоритет, success_count as Успехов, fail_count as Неудач FROM wifi_networks ORDER BY priority DESC", wifi_conn)
        wifi_conn.close()
        print(f"Wi-Fi сети: {len(wifi_df)} записей")
    except Exception as e:
        wifi_df = pd.DataFrame()
        print(f"Нет данных по Wi-Fi сетям: {e}")
    
    # Статистика
    total_switches = len(history_df)
    success_switches = len(history_df[history_df['Результат'] == 'Успех']) if not history_df.empty else 0
    failed_switches = total_switches - success_switches
    success_rate = round((success_switches / total_switches * 100), 1) if total_switches > 0 else 0
    
    # Создаём Excel
    output_file = os.path.join(OUTPUT_DIR, f"Network_Stats_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
    
    with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
        summary_data = {
            'Параметр': [
                'NEURAL_ARCHITECT_PREMIUM++ v8.3',
                f'Отчёт за период: {period}',
                f'Дата отчёта: {end_date.strftime("%Y-%m-%d %H:%M:%S")}',
                f'Период с: {start_date.strftime("%Y-%m-%d %H:%M:%S")}',
                f'Период по: {end_date.strftime("%Y-%m-%d %H:%M:%S")}',
                '',
                'ОСНОВНАЯ СТАТИСТИКА',
                f'Всего переключений: {total_switches}',
                f'Успешных: {success_switches}',
                f'Неудачных: {failed_switches}',
                f'Процент успеха: {success_rate}%'
            ]
        }
        summary_df = pd.DataFrame(summary_data)
        summary_df.to_excel(writer, sheet_name='Сводка', index=False, header=False)
        
        if not history_df.empty:
            history_df.to_excel(writer, sheet_name='История', index=False)
        if not daily_stats.empty:
            daily_stats.to_excel(writer, sheet_name='По дням', index=False)
        if not triggers_df.empty:
            triggers_df.to_excel(writer, sheet_name='Триггеры', index=False)
        if not wifi_df.empty:
            wifi_df.to_excel(writer, sheet_name='Wi-Fi сети', index=False)
    
    print(f"\n✅ Excel файл создан: {output_file}")
    print(f"\nИТОГИ ЗА ПЕРИОД ({period}):")
    print(f"   Переключений: {total_switches}")
    print(f"   Успешных: {success_switches}")
    print(f"   Неудачных: {failed_switches}")
    print(f"   Успешность: {success_rate}%")
    
    return output_file

if __name__ == "__main__":
    if len(sys.argv) > 1:
        period = sys.argv[1]
    else:
        print("\nВыберите период:")
        print("  1 - За день")
        print("  2 - За неделю")
        print("  3 - За месяц")
        print("  4 - За год")
        print("  5 - За всё время")
        choice = input("\nВаш выбор: ")
        periods = {"1": "day", "2": "week", "3": "month", "4": "year", "5": "all"}
        period = periods.get(choice, "day")
    
    export_to_excel(period)
