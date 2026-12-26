import configparser
import csv
import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import pystray
from PIL import Image, ImageDraw
import pymysql
import requests

CONFIG_FILE = "config.ini"


class DBMonitorApp:

  def __init__(self, root):
    self.root = root
    self.root.title(
        "HOSxP / DB Monitor Dashboard & Advanced Performance Graphs"
    )
    self.root.geometry("1200x800")

    self.db_host = ""
    self.db_name = ""
    self.db_user = ""
    self.db_pass = ""
    self.db_port = 3306
    self.discord_webhook = ""
    self.ignored_ips = []

    self.auto_refresh_var = tk.BooleanVar(value=True)
    self.alerted_ids = set()
    self.current_sort_col = None
    self.current_sort_reverse = False

    self.last_written_bytes = None
    self.last_check_time = None

    self.time_history = []
    self.io_history = []
    self.active_query_history = []
    self.connection_history = []

    self.tray_icon = None
    self.after_id = None

    self.load_config()
    self.create_widgets()

    # ดักจับปุ่มปิด (X) เพื่อย่อลง Tray แทนการปิดโปรแกรม
    self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

    self.send_discord_message(
        "🚀 **HOSxP DB Monitor** เริ่มต้นทำงานและเชื่อมต่อระบบแล้ว (Online)"
    )

    self.refresh_data()
    self.check_auto_refresh()

  def load_config(self):
    self.config = configparser.ConfigParser()
    if os.path.exists(CONFIG_FILE):
      self.config.read(CONFIG_FILE)
      if self.config.has_section("Database"):
        self.db_host = self.config.get("Database", "host", fallback="")
        self.db_name = self.config.get("Database", "dbname", fallback="")
        self.db_user = self.config.get("Database", "user", fallback="")
        self.db_pass = self.config.get("Database", "password", fallback="")
        self.db_port = self.config.getint("Database", "port", fallback=3306)
        self.discord_webhook = self.config.get("Database", "webhook", fallback="")
        raw_ips = self.config.get("Database", "ignored_ips", fallback="")
        self.ignored_ips = [
            ip.strip() for ip in raw_ips.split(",") if ip.strip()
        ]

  def save_config(self):
    ips_str = ",".join(self.ignored_ips)
    self.config["Database"] = {
        "host": self.entry_host.get(),
        "dbname": self.entry_dbname.get(),
        "user": self.entry_user.get(),
        "password": self.entry_pass.get(),
        "port": self.entry_port.get(),
        "webhook": self.entry_webhook.get(),
        "ignored_ips": ips_str,
    }
    with open(CONFIG_FILE, "w") as configfile:
      self.config.write(configfile)

    self.db_host = self.entry_host.get()
    self.db_name = self.entry_dbname.get()
    self.db_user = self.entry_user.get()
    self.db_pass = self.entry_pass.get()
    self.db_port = int(self.entry_port.get())
    self.discord_webhook = self.entry_webhook.get()

    messagebox.showinfo("สำเร็จ", "บันทึกค่า Config เรียบร้อยแล้ว!")
    self.config_window.destroy()
    self.refresh_data()

  def test_connection(self):
    h = self.entry_host.get()
    d = self.entry_dbname.get()
    u = self.entry_user.get()
    p = self.entry_pass.get()
    pr = self.entry_port.get()

    try:
      connection = pymysql.connect(
          host=h,
          user=u,
          password=p,
          database=d,
          port=int(pr) if pr else 3306,
          charset="utf8mb4",
          connect_timeout=3,
      )
      connection.close()
      messagebox.showinfo(
          "สำเร็จ", "🎉 ทดสอบเชื่อมต่อฐานข้อมูลสำเร็จ (Connection Successful!)"
      )
    except Exception as e:
      messagebox.showerror("ล้มเหลว", f"❌ เชื่อมต่อไม่สำเร็จ:\n{str(e)}")

  def test_discord_webhook(self):
    webhook_url = self.entry_webhook.get()
    if not webhook_url:
      messagebox.showwarning("แจ้งเตือน", "กรุณากรอก Discord Webhook URL ก่อนกดทดสอบ")
      return
    try:
      response = requests.post(
          webhook_url,
          json={
              "content": (
                  "🧪 **[Test Message]** ทดสอบการเชื่อมต่อ Discord Webhook"
                  " จากโปรแกรม Monitor สำเร็จ!"
              )
          },
          timeout=3,
      )
      if response.status_code in [200, 204]:
        messagebox.showinfo(
            "สำเร็จ", "🎉 ส่งข้อความทดสอบไปที่ Discord สำเร็จแล้ว!"
        )
      else:
        messagebox.showerror(
            "ล้มเหลว",
            f"Discord ตอบกลับด้วยรหัสข้อผิดพลาด: {response.status_code}",
        )
    except Exception as e:
      messagebox.showerror("ล้มเหลว", f"ไม่สามารถส่งข้อความได้:\n{str(e)}")

  def add_ip_to_list(self):
    ip = self.entry_new_ip.get().strip()
    if ip and ip not in self.ignored_ips:
      self.ignored_ips.append(ip)
      self.ip_listbox.insert(tk.END, ip)
      self.entry_new_ip.delete(0, tk.END)

  def remove_ip_from_list(self):
    selected_indices = self.ip_listbox.curselection()
    if selected_indices:
      index = selected_indices[0]
      ip_val = self.ip_listbox.get(index)
      self.ip_listbox.delete(index)
      if ip_val in self.ignored_ips:
        self.ignored_ips.remove(ip_val)

  def add_selected_ip_from_dashboard(self):
    selected_item = self.tree.selection()
    if not selected_item:
      messagebox.showwarning(
          "แจ้งเตือน", "กรุณาคลิกเลือกแถวในตาราง Dashboard ด้านหลังก่อน"
      )
      return
    item_values = self.tree.item(selected_item, "values")
    host_val = item_values[2]
    if host_val and host_val not in ("-", "Error"):
      client_ip = host_val.split(":")[0]
      if client_ip not in self.ignored_ips:
        self.ignored_ips.append(client_ip)
        self.ip_listbox.insert(tk.END, client_ip)
        messagebox.showinfo("สำเร็จ", f"เพิ่ม IP {client_ip} เข้าสู่รายการละเว้นแล้ว")
      else:
        messagebox.showinfo("แจ้งเตือน", f"IP {client_ip} มีอยู่ในรายการอยู่แล้ว")

  def open_config_window(self):
    self.config_window = tk.Toplevel(self.root)
    self.config_window.title("ตั้งค่าระบบ & จัดการ IP ละเว้น (Config)")
    self.config_window.geometry("500x620")

    tk.Label(self.config_window, text="Host IP:", font=("Arial", 10)).pack(
        anchor="w", padx=20, pady=2
    )
    self.entry_host = tk.Entry(self.config_window, width=50)
    self.entry_host.pack(padx=20)
    self.entry_host.insert(0, self.db_host)

    tk.Label(
        self.config_window, text="Database Name:", font=("Arial", 10)
    ).pack(anchor="w", padx=20, pady=2)
    self.entry_dbname = tk.Entry(self.config_window, width=50)
    self.entry_dbname.pack(padx=20)
    self.entry_dbname.insert(0, self.db_name)

    tk.Label(self.config_window, text="User:", font=("Arial", 10)).pack(
        anchor="w", padx=20, pady=2
    )
    self.entry_user = tk.Entry(self.config_window, width=50)
    self.entry_user.pack(padx=20)
    self.entry_user.insert(0, self.db_user)

    tk.Label(self.config_window, text="Password:", font=("Arial", 10)).pack(
        anchor="w", padx=20, pady=2
    )
    self.entry_pass = tk.Entry(self.config_window, width=50, show="*")
    self.entry_pass.pack(padx=20)
    self.entry_pass.insert(0, self.db_pass)

    tk.Label(self.config_window, text="Port:", font=("Arial", 10)).pack(
        anchor="w", padx=20, pady=2
    )
    self.entry_port = tk.Entry(self.config_window, width=50)
    self.entry_port.pack(padx=20)
    self.entry_port.insert(0, str(self.db_port))

    tk.Label(
        self.config_window, text="Discord Webhook URL:", font=("Arial", 10)
    ).pack(anchor="w", padx=20, pady=2)
    self.entry_webhook = tk.Entry(self.config_window, width=50)
    self.entry_webhook.pack(padx=20)
    self.entry_webhook.insert(0, self.discord_webhook)

    tk.Label(
        self.config_window,
        text="รายการ IP ที่ต้องการละเว้นการแจ้งเตือน:",
        font=("Arial", 10, "bold"),
    ).pack(anchor="w", padx=20, pady=(10, 2))

    frame_ip = tk.Frame(self.config_window)
    frame_ip.pack(padx=20, fill=tk.BOTH, expand=True)

    self.ip_listbox = tk.Listbox(frame_ip, height=5, width=40)
    self.ip_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    for ip in self.ignored_ips:
      self.ip_listbox.insert(tk.END, ip)

    scrollbar_ip = ttk.Scrollbar(
        frame_ip, orient=tk.VERTICAL, command=self.ip_listbox.yview
    )
    self.ip_listbox.configure(yscroll=scrollbar_ip.set)
    scrollbar_ip.pack(side=tk.RIGHT, fill=tk.Y)

    frame_ip_btn = tk.Frame(self.config_window, pady=5)
    frame_ip_btn.pack(padx=20, fill=tk.X)

    self.entry_new_ip = tk.Entry(frame_ip_btn, width=20)
    self.entry_new_ip.pack(side=tk.LEFT, padx=2)

    tk.Button(
        frame_ip_btn,
        text="➕ เพิ่ม IP",
        command=self.add_ip_to_list,
        bg="#27ae60",
        fg="white",
        width=10,
    ).pack(side=tk.LEFT, padx=2)

    tk.Button(
        frame_ip_btn,
        text="📥 ดึงจากตาราง",
        command=self.add_selected_ip_from_dashboard,
        bg="#2980b9",
        fg="white",
        width=11,
    ).pack(side=tk.LEFT, padx=2)

    tk.Button(
        frame_ip_btn,
        text="❌ ลบที่เลือก",
        command=self.remove_ip_from_list,
        bg="#c0392b",
        fg="white",
        width=9,
    ).pack(side=tk.RIGHT, padx=2)

    btn_box = tk.Frame(self.config_window, pady=10)
    btn_box.pack()

    tk.Button(
        btn_box,
        text="🔌 Test DB",
        command=self.test_connection,
        bg="#e67e22",
        fg="white",
        width=10,
    ).pack(side=tk.LEFT, padx=3)
    tk.Button(
        btn_box,
        text="🧪 Test Webhook",
        command=self.test_discord_webhook,
        bg="#9b59b6",
        fg="white",
        width=13,
    ).pack(side=tk.LEFT, padx=3)
    tk.Button(
        btn_box,
        text="💾 บันทึกทั้งหมด",
        command=self.save_config,
        bg="green",
        fg="white",
        width=12,
    ).pack(side=tk.LEFT, padx=3)

  def sort_column(self, col, reverse):
    self.current_sort_col = col
    self.current_sort_reverse = reverse

    l = [(self.tree.set(k, col), k) for k in self.tree.get_children("")]
    try:
      l.sort(key=lambda t: float(t[0]), reverse=reverse)
    except ValueError:
      l.sort(key=lambda t: str(t[0]).lower(), reverse=reverse)

    for index, (val, k) in enumerate(l):
      self.tree.move(k, "", index)

    self.tree.heading(
        col, command=lambda: self.sort_column(col, not reverse)
    )

  def create_widgets(self):
    menubar = tk.Menu(self.root)
    self.root.config(menu=menubar)
    settings_menu = tk.Menu(menubar, tearoff=0)
    menubar.add_cascade(label="ตั้งค่า (Settings)", menu=settings_menu)
    settings_menu.add_command(
        label="ตั้งค่า Database & Discord", command=self.open_config_window
    )

    title_frame = tk.Frame(self.root, bg="#2c3e50", height=45)
    title_frame.pack(fill=tk.X)
    tk.Label(
        title_frame,
        text=(
            "📊 HOSxP Database Monitor Dashboard & Advanced Performance Graphs"
        ),
        bg="#2c3e50",
        fg="white",
        font=("Arial", 12, "bold"),
    ).pack(pady=8)

    control_frame = tk.Frame(self.root, pady=6)
    control_frame.pack(fill=tk.X, padx=10)

    tk.Button(
        control_frame,
        text="🔄 รีเฟรชข้อมูล",
        command=self.refresh_data,
        bg="#3498db",
        fg="white",
        font=("Arial", 9, "bold"),
    ).pack(side=tk.LEFT, padx=2)

    tk.Checkbutton(
        control_frame,
        text="🔄 Auto-Refresh (ทุก 5 วิ)",
        variable=self.auto_refresh_var,
        font=("Arial", 9),
    ).pack(side=tk.LEFT, padx=10)

    tk.Button(
        control_frame,
        text="❌ Kill Process ที่เลือก",
        command=self.kill_process,
        bg="#e74c3c",
        fg="white",
        font=("Arial", 9, "bold"),
    ).pack(side=tk.RIGHT, padx=2)

    tk.Button(
        control_frame,
        text="📥 Export CSV",
        command=self.export_csv,
        bg="#27ae60",
        fg="white",
        font=("Arial", 9, "bold"),
    ).pack(side=tk.RIGHT, padx=10)

    paned_window = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
    paned_window.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

    table_frame = tk.Frame(paned_window)
    paned_window.add(table_frame, weight=2)

    columns = (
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
    self.tree = ttk.Treeview(table_frame, columns=columns, show="headings")

    for col in columns:
      self.tree.heading(
          col,
          text=col,
          command=lambda c=col: self.sort_column(c, False),
      )
      self.tree.column(col, width=110)
    self.tree.column("Info", width=230)

    self.context_menu = tk.Menu(self.root, tearoff=0)
    self.context_menu.add_command(
        label="📋 Copy ข้อความในช่องนี้", command=self.copy_cell_text
    )
    self.context_menu.add_command(
        label="📋 Copy ข้อมูลทั้งแถว", command=self.copy_row_text
    )

    self.tree.bind("<Button-3>", self.show_context_menu)
    self.tree.bind("<Control-1>", self.show_context_menu)

    scrollbar = ttk.Scrollbar(
        table_frame, orient=tk.VERTICAL, command=self.tree.yview
    )
    self.tree.configure(yscroll=scrollbar.set)

    self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    graph_frame = tk.Frame(paned_window)
    paned_window.add(graph_frame, weight=1)

    self.fig, (self.ax1, self.ax2, self.ax3) = plt.subplots(
        1, 3, figsize=(12, 2.5), dpi=100
    )
    self.fig.patch.set_facecolor("#f0f0f0")

    self.ax1.set_facecolor("#ffffff")
    self.ax1.set_title("Master Disk Write (MB/s)", fontsize=9, fontweight="bold")
    self.ax1.tick_params(labelsize=7)
    self.ax1.grid(True, linestyle="--", alpha=0.5)

    self.ax2.set_facecolor("#ffffff")
    self.ax2.set_title("Active Queries (Queries)", fontsize=9, fontweight="bold")
    self.ax2.tick_params(labelsize=7)
    self.ax2.grid(True, linestyle="--", alpha=0.5)

    self.ax3.set_facecolor("#ffffff")
    self.ax3.set_title("Total Connections", fontsize=9, fontweight="bold")
    self.ax3.tick_params(labelsize=7)
    self.ax3.grid(True, linestyle="--", alpha=0.5)

    self.fig.tight_layout()

    self.canvas = FigureCanvasTkAgg(self.fig, master=graph_frame)
    self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

  def create_tray_icon_image(self):
    image = Image.new("RGB", (64, 64), color=(44, 62, 80))
    dc = ImageDraw.Draw(image)
    dc.rectangle((16, 16, 48, 48), fill=(41, 128, 185))
    return image

  def hide_to_tray(self):
    self.root.withdraw()
    if not self.tray_icon:
      menu = pystray.Menu(
          pystray.MenuItem(
              "เปิดโปรแกรม (Show)", self.show_from_tray, default=True
          ),
          pystray.MenuItem("ปิดโปรแกรม (Exit)", self.exit_app),
      )
      self.tray_icon = pystray.Icon(
          "HOSxP Monitor",
          self.create_tray_icon_image(),
          "HOSxP DB Monitor",
          menu,
      )
      import threading

      threading.Thread(target=self.tray_icon.run, daemon=True).start()

  def show_from_tray(self, icon, item):
    if self.tray_icon:
      self.tray_icon.stop()
      self.tray_icon = None
    self.root.after(0, self.restore_window)

  def restore_window(self):
    self.root.deiconify()
    self.root.lift()
    self.root.focus_force()

  def exit_app(self, icon, item):
    # หยุดการทำงานของ Tray Icon
    if self.tray_icon:
      self.tray_icon.stop()
    # ยกเลิก Loop Auto-refresh
    if self.after_id:
      self.root.after_cancel(self.after_id)
    try:
      self.root.destroy()
    except:
      pass
    # บังคับปิดกระบวนการทั้งหมดในระบบปฏิบัติการและ Task Manager ทันที
    os._exit(0)

  def show_context_menu(self, event):
    region = self.tree.identify("region", event.x, event.y)
    if region == "cell" or region == "tree":
      item = self.tree.identify_row(event.y)
      if item:
        self.tree.selection_set(item)
        col_id = self.tree.identify_column(event.x)
        self.clicked_col_index = int(col_id.replace("#", "")) - 1
        self.context_menu.tk_popup(event.x_root, event.y_root)

  def copy_cell_text(self):
    selected_item = self.tree.selection()
    if selected_item:
      item_values = self.tree.item(selected_item, "values")
      if (
          hasattr(self, "clicked_col_index")
          and 0 <= self.clicked_col_index < len(item_values)
      ):
        cell_value = item_values[self.clicked_col_index]
        self.root.clipboard_clear()
        self.root.clipboard_append(str(cell_value))
        messagebox.showinfo(
            "สำเร็จ", f"คัดลอกข้อความ: '{cell_value}' ไปยังคลิปบอร์ดแล้ว"
        )

  def copy_row_text(self):
    selected_item = self.tree.selection()
    if selected_item:
      item_values = self.tree.item(selected_item, "values")
      row_text = "\t".join([str(v) for v in item_values])
      self.root.clipboard_clear()
      self.root.clipboard_append(row_text)
      messagebox.showinfo(
          "สำเร็จ", "คัดลอกข้อมูลทั้งแถวไปยังคลิปบอร์ดเรียบร้อยแล้ว"
      )

  def check_auto_refresh(self):
    if self.auto_refresh_var.get():
      self.refresh_data()
    self.after_id = self.root.after(5000, self.check_auto_refresh)

  def send_discord_message(self, message):
    if not self.discord_webhook:
      return
    try:
      requests.post(self.discord_webhook, json={"content": message}, timeout=3)
    except Exception as e:
      print("Discord Error:", e)

  def send_discord_alert(
      self, q_id, db_user, host, user_name, comp_name, time_sec, info
  ):
    message = (
        f"🚨 **[HOSxP Alert] พบคำสั่ง Query รันค้างนานผิดปกติ!**\n"
        f"• **Process ID:** `{q_id}`\n"
        f"• **ชื่อผู้ใช้งาน (HOSxP):** `{user_name}`\n"
        f"• **ชื่อคอมพิวเตอร์:** `{comp_name}`\n"
        f"• **DB User:** `{db_user}` | **Host IP:** `{host}`\n"
        f"• **รันค้างนาน:** `{time_sec} วินาที`\n"
        f"• **SQL Statement ที่กำลังรัน:** ```sql\n{str(info)[:600]}\n```"
    )
    self.send_discord_message(message)

  def kill_process(self):
    selected_item = self.tree.selection()
    if not selected_item:
      messagebox.showwarning(
          "แจ้งเตือน", "กรุณาคลิกเลือกแถว Process ที่ต้องการ Kill ในตารางก่อน"
      )
      return

    item_values = self.tree.item(selected_item, "values")
    query_id = item_values[0]

    if query_id in ("-", "Error", ""):
      return

    if messagebox.askyesno(
        "ยืนยันการ Kill",
        f"⚠️ คุณต้องการบังคับปิด (Kill) Process ID: {query_id} นี้ใช่หรือไม่?",
    ):
      try:
        connection = pymysql.connect(
            host=self.db_host,
            user=self.db_user,
            password=self.db_pass,
            database=self.db_name,
            port=int(self.db_port),
            charset="utf8mb4",
        )
        with connection.cursor() as cursor:
          cursor.execute(f"KILL {query_id}")
        connection.close()
        messagebox.showinfo("สำเร็จ", f"Kill Process ID {query_id} เรียบร้อยแล้ว")
        self.refresh_data()
      except Exception as e:
        messagebox.showerror("Error", f"ไม่สามารถ Kill ได้:\n{str(e)}")

  def export_csv(self):
    file_path = filedialog.asksaveasfilename(
        defaultextension=".csv",
        filetypes=[("CSV Files", "*.csv")],
        initialfile="db_processlist.csv",
    )
    if not file_path:
      return
    try:
      with open(file_path, mode="w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "ID",
            "DB User",
            "Host IP",
            "HOSxP User Name",
            "Computer Name",
            "db",
            "Command",
            "Time",
            "Info",
        ])
        for item in self.tree.get_children():
          writer.writerow(self.tree.item(item, "values"))
      messagebox.showinfo("สำเร็จ", "ส่งออกไฟล์ข้อมูลเรียบร้อยแล้ว!")
    except Exception as e:
      messagebox.showerror("Error", f"ไม่สามารถบันทึกไฟล์ได้: {str(e)}")

  def update_graphs(self, mb_per_sec, active_queries, total_connections):
    current_time_str = time.strftime("%H:%M:%S")

    self.time_history.append(current_time_str)
    self.io_history.append(mb_per_sec)
    self.active_query_history.append(active_queries)
    self.connection_history.append(total_connections)

    if len(self.time_history) > 12:
      self.time_history.pop(0)
      self.io_history.pop(0)
      self.active_query_history.pop(0)
      self.connection_history.pop(0)

    self.ax1.clear()
    self.ax1.set_facecolor("#ffffff")
    self.ax1.plot(
        self.time_history,
        self.io_history,
        color="#2980b9",
        lw=2,
        marker="o",
        ms=3,
    )
    self.ax1.set_title("Master Disk Write (MB/s)", fontsize=9, fontweight="bold")
    self.ax1.tick_params(labelsize=7)
    self.ax1.set_xticklabels(self.time_history, rotation=20, fontsize=6)
    self.ax1.grid(True, linestyle="--", alpha=0.5)

    self.ax2.clear()
    self.ax2.set_facecolor("#ffffff")
    self.ax2.plot(
        self.time_history,
        self.active_query_history,
        color="#e67e22",
        lw=2,
        marker="o",
        ms=3,
    )
    self.ax2.set_title("Active Queries", fontsize=9, fontweight="bold")
    self.ax2.tick_params(labelsize=7)
    self.ax2.set_xticklabels(self.time_history, rotation=20, fontsize=6)
    self.ax2.grid(True, linestyle="--", alpha=0.5)

    self.ax3.clear()
    self.ax3.set_facecolor("#ffffff")
    self.ax3.plot(
        self.time_history,
        self.connection_history,
        color="#27ae60",
        lw=2,
        marker="o",
        ms=3,
    )
    self.ax3.set_title("Total Connections", fontsize=9, fontweight="bold")
    self.ax3.tick_params(labelsize=7)
    self.ax3.set_xticklabels(self.time_history, rotation=20, fontsize=6)
    self.ax3.grid(True, linestyle="--", alpha=0.5)

    self.fig.tight_layout()
    self.canvas.draw()

  def refresh_data(self):
    for item in self.tree.get_children():
      self.tree.delete(item)

    if not self.db_host or not self.db_name:
      self.tree.insert(
          "",
          tk.END,
          values=(
              "-",
              "-",
              "-",
              "-",
              "-",
              "-",
              "-",
              "-",
              "⚠️ กรุณาไปที่เมนู 'ตั้งค่า' เพื่อใส่ข้อมูลเชื่อมต่อฐานข้อมูลก่อน",
          ),
      )
      return

    current_active_ids = set()
    try:
      connection = pymysql.connect(
          host=self.db_host,
          user=self.db_user,
          password=self.db_pass,
          database=self.db_name,
          port=int(self.db_port),
          charset="utf8mb4",
          connect_timeout=3,
      )
      with connection.cursor() as cursor:
        cursor.execute("SHOW GLOBAL STATUS LIKE 'Innodb_data_written';")
        res_status = cursor.fetchone()
        mb_per_sec = 0.0
        if res_status:
          current_written_bytes = int(res_status[1])
          current_time = time.time()

          if self.last_written_bytes is not None and self.last_check_time is not None:
            time_diff = current_time - self.last_check_time
            if time_diff > 0:
              bytes_diff = current_written_bytes - self.last_written_bytes
              mb_per_sec = (bytes_diff / (1024 * 1024)) / time_diff

              if mb_per_sec >= 5.0:
                self.send_discord_message(
                    f"⚠️ **[Master Server Disk IO Alert] ตรวจพบการเขียนดิสก์บนฐานข้อมูลสูงผิดปกติ!**\n"
                    f"• **ความเร็ว Disk Write:** `{mb_per_sec:.2f} MB/s`\n"
                    f"• เซิร์ฟเวอร์กำลังมีการเขียนข้อมูลลงดิสก์ปริมาณมาก"
                )

          self.last_written_bytes = current_written_bytes
          self.last_check_time = current_time

        cursor.execute("SHOW STATUS LIKE 'Threads_connected';")
        res_conn = cursor.fetchone()
        total_connections = int(res_conn[1]) if res_conn else 0

        sql = """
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
                LEFT JOIN onlineuser o ON SUBSTRING_INDEX(p.host, ':', 1) = o.ip_address
                LEFT JOIN opduser u ON o.kskloginname = u.loginname
            """
        cursor.execute(sql)
        result = cursor.fetchall()

        active_queries = 0
        for row in result:
          (
              q_id,
              db_user,
              host,
              db,
              command,
              time_sec,
              info,
              user_fullname,
              comp_name,
          ) = (
              row[0],
              row[1],
              row[2],
              row[3],
              row[4],
              row[5],
              row[6],
              row[7],
              row[8],
          )

          if command == "Query":
            active_queries += 1

          display_row = (
              q_id,
              db_user,
              host,
              user_fullname,
              comp_name,
              db,
              command,
              time_sec,
              info,
          )
          self.tree.insert("", tk.END, values=display_row)

          current_active_ids.add(str(q_id))

          client_ip = host.split(":")[0] if host else ""

          if (
              command == "Query"
              and time_sec > 30
              and str(q_id) not in self.alerted_ids
          ):
            is_ignored = any(
                ignored_ip in client_ip for ignored_ip in self.ignored_ips
            )
            if not is_ignored:
              self.send_discord_alert(
                  q_id,
                  db_user,
                  host,
                  user_fullname,
                  comp_name,
                  time_sec,
                  info,
              )
              self.alerted_ids.add(str(q_id))
            else:
              self.alerted_ids.add(str(q_id))

        self.update_graphs(mb_per_sec, active_queries, total_connections)

      if self.current_sort_col:
        self.sort_column(self.current_sort_col, self.current_sort_reverse)

      self.alerted_ids = self.alerted_ids.intersection(current_active_ids)
      connection.close()
    except Exception as e:
      self.tree.insert(
          "",
          tk.END,
          values=(
              "Error",
              "-",
              "-",
              "-",
              "-",
              "-",
              "-",
              "-",
              f"เชื่อมต่อฐานข้อมูลไม่สำเร็จ: {str(e)}",
          ),
      )


if __name__ == "__main__":
  root = tk.Tk()
  app = DBMonitorApp(root)
  root.mainloop()