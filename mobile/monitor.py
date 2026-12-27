import time

import pymysql
import requests


PROCESS_COLUMNS = (
    "ID",
    "DB User",
    "Host IP",
    "HOSxP User Name",
    "Computer Name",
    "db",
    "Command",
    "Time",
    "Info",
)


def sort_processes(rows, column, reverse=False):
    """Sort process rows numerically when possible, otherwise alphabetically."""
    if column not in PROCESS_COLUMNS:
        raise ValueError(f"Unknown process column: {column}")

    def sort_key(row):
        value = row.get(column, "")
        try:
            return (0, float(value))
        except (TypeError, ValueError):
            return (1, str(value).lower())

    return sorted(rows, key=sort_key, reverse=reverse)


def paginate_processes(rows, page, page_size):
    if page_size < 1:
        raise ValueError("Page size must be greater than zero")

    page_count = max(1, (len(rows) + page_size - 1) // page_size)
    page = min(max(page, 0), page_count - 1)
    start = page * page_size
    return rows[start : start + page_size], page, page_count


class MonitorService:
    def __init__(self):
        self.alerted_ids = set()
        self.last_written_bytes = None
        self.last_check_time = None

    @staticmethod
    def connect(settings, timeout=3):
        return pymysql.connect(
            host=settings.get("host", ""),
            user=settings.get("user", ""),
            password=settings.get("password", ""),
            database=settings.get("dbname", ""),
            port=int(settings.get("port") or 3306),
            charset="utf8mb4",
            connect_timeout=timeout,
        )

    def test_connection(self, settings):
        connection = self.connect(settings)
        connection.close()

    @staticmethod
    def send_discord_message(webhook, message):
        if not webhook:
            return
        response = requests.post(
            webhook, json={"content": message}, timeout=3
        )
        response.raise_for_status()

    def refresh(self, settings, ignored_ips):
        connection = self.connect(settings)
        rows = []
        alerts = []
        current_active_ids = set()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SHOW GLOBAL STATUS LIKE 'Innodb_data_written';"
                )
                status = cursor.fetchone()
                mb_per_sec = 0.0
                if status:
                    current_written_bytes = int(status[1])
                    current_time = time.time()
                    if (
                        self.last_written_bytes is not None
                        and self.last_check_time is not None
                    ):
                        time_diff = current_time - self.last_check_time
                        if time_diff > 0:
                            bytes_diff = (
                                current_written_bytes - self.last_written_bytes
                            )
                            mb_per_sec = (
                                bytes_diff / (1024 * 1024)
                            ) / time_diff
                            if mb_per_sec >= 5.0:
                                alerts.append(
                                    "⚠️ [Master Server Disk IO Alert] "
                                    "ตรวจพบการเขียนดิสก์บนฐานข้อมูลสูงผิดปกติ!\n"
                                    f"• ความเร็ว Disk Write: "
                                    f"`{mb_per_sec:.2f} MB/s`\n"
                                    "• เซิร์ฟเวอร์กำลังมีการเขียนข้อมูล"
                                    "ลงดิสก์ปริมาณมาก"
                                )
                    self.last_written_bytes = current_written_bytes
                    self.last_check_time = current_time

                cursor.execute("SHOW STATUS LIKE 'Threads_connected';")
                status = cursor.fetchone()
                total_connections = int(status[1]) if status else 0

                cursor.execute(
                    """
                    SELECT
                        p.id,
                        p.user,
                        p.host,
                        p.db,
                        p.command,
                        p.time,
                        p.info,
                        COALESCE(u.name, o.kskloginname, '-') AS user_fullname,
                        COALESCE(o.computername, '-') AS comp_name
                    FROM information_schema.PROCESSLIST p
                    LEFT JOIN onlineuser o
                      ON SUBSTRING_INDEX(p.host, ':', 1) = o.ip_address
                    LEFT JOIN opduser u ON o.kskloginname = u.loginname
                    """
                )
                result = cursor.fetchall()

            active_queries = 0
            seen_process_ids = set()
            for row in result:
                (
                    process_id,
                    db_user,
                    host,
                    database,
                    command,
                    time_sec,
                    info,
                    user_name,
                    computer_name,
                ) = row
                process_id_key = str(process_id)
                if process_id_key in seen_process_ids:
                    continue
                seen_process_ids.add(process_id_key)

                if command == "Query":
                    active_queries += 1

                display_row = {
                    "ID": process_id,
                    "DB User": db_user,
                    "Host IP": host,
                    "HOSxP User Name": user_name,
                    "Computer Name": computer_name,
                    "db": database,
                    "Command": command,
                    "Time": time_sec,
                    "Info": info,
                }
                rows.append(display_row)
                current_active_ids.add(process_id_key)

                client_ip = host.split(":")[0] if host else ""
                if (
                    command == "Query"
                    and time_sec > 30
                    and process_id_key not in self.alerted_ids
                ):
                    is_ignored = any(
                        ignored_ip in client_ip for ignored_ip in ignored_ips
                    )
                    if not is_ignored:
                        alerts.append(
                            self.query_alert(
                                process_id_key,
                                db_user,
                                host,
                                user_name,
                                computer_name,
                                time_sec,
                                info,
                            )
                        )
                    self.alerted_ids.add(process_id_key)

            self.alerted_ids.intersection_update(current_active_ids)
            return rows, {
                "write_rate": mb_per_sec,
                "active_queries": active_queries,
                "connections": total_connections,
            }, alerts
        finally:
            connection.close()

    @staticmethod
    def query_alert(
        process_id, db_user, host, user_name, computer_name, time_sec, info
    ):
        return (
            "🚨 [HOSxP Alert] พบคำสั่ง Query รันค้างนานผิดปกติ!\n"
            f"• Process ID: `{process_id}`\n"
            f"• ชื่อผู้ใช้งาน (HOSxP): `{user_name}`\n"
            f"• ชื่อคอมพิวเตอร์: `{computer_name}`\n"
            f"• DB User: `{db_user}` | Host IP: `{host}`\n"
            f"• รันค้างนาน: `{time_sec} วินาที`\n"
            f"• SQL Statement ที่กำลังรัน: ```sql\n{str(info)[:600]}\n```"
        )

    def kill_process(self, settings, process_id):
        process_id = int(process_id)
        connection = self.connect(settings, timeout=5)
        try:
            with connection.cursor() as cursor:
                cursor.execute(f"KILL {process_id}")
        finally:
            connection.close()
