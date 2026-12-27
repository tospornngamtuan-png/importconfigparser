import configparser
import csv
import io
import os
import threading
from datetime import datetime

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.metrics import dp, sp
from kivy.properties import ListProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen, ScreenManager
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.switch import Switch
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.graphics import Color, Line, Rectangle
from kivy.utils import platform

from monitor import (
    MonitorService,
    PROCESS_COLUMNS,
    paginate_processes,
    sort_processes,
)


THAI_FONT = "NotoSansThai"
LabelBase.register(
    name=THAI_FONT,
    fn_regular=os.path.join(os.path.dirname(__file__), "assets", "NotoSansThai.ttf"),
)

BACKGROUND = (0.95, 0.97, 0.99, 1)
NAVY = (0.11, 0.20, 0.32, 1)
BLUE = (0.12, 0.48, 0.78, 1)
MUTED = (0.36, 0.42, 0.49, 1)
CARD = (1, 1, 1, 1)


def make_label(text="", size=14, color=NAVY, **kwargs):
    return Label(
        text=text,
        font_size=sp(size),
        font_name=THAI_FONT,
        color=color,
        halign="left",
        valign="middle",
        **kwargs,
    )


def make_button(text, callback, color=BLUE, height=48):
    button = Button(
        text=text,
        size_hint_y=None,
        height=dp(height),
        background_normal="",
        background_color=color,
        color=(1, 1, 1, 1),
        font_size=sp(14),
        font_name=THAI_FONT,
    )
    button.bind(on_release=callback)
    return button


def make_input(hint, text="", password=False):
    return TextInput(
        hint_text=hint,
        text=text,
        password=password,
        multiline=False,
        size_hint_y=None,
        height=dp(48),
        padding=(dp(12), dp(12)),
        font_size=sp(15),
        font_name=THAI_FONT,
    )


class PlotArea(Widget):
    values = ListProperty([])
    plot_color = ListProperty([0.12, 0.48, 0.78, 1])

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(pos=self.redraw, size=self.redraw, values=self.redraw)

    def redraw(self, *_args):
        self.canvas.clear()
        with self.canvas:
            Color(0.96, 0.97, 0.98, 1)
            Rectangle(pos=self.pos, size=self.size)
            Color(0.84, 0.87, 0.90, 1)
            for fraction in (0.25, 0.5, 0.75):
                y = self.y + self.height * fraction
                Line(points=[self.x, y, self.right, y], width=0.7)
            if not self.values:
                return
            values = [float(value) for value in self.values]
            maximum = max(max(values), 1)
            padding = dp(8)
            width = max(self.width - padding * 2, 1)
            height = max(self.height - padding * 2, 1)
            points = []
            for index, value in enumerate(values):
                x = self.x + padding + width * index / max(len(values) - 1, 1)
                y = self.y + padding + height * value / maximum
                points.extend((x, y))
            Color(*self.plot_color)
            if len(points) >= 4:
                Line(points=points, width=1.8)
            else:
                x, y = points
                Line(circle=(x, y, dp(3)), width=1.8)


class HistoryChart(BoxLayout):
    value_text = StringProperty("—")

    def __init__(self, title, color, **kwargs):
        super().__init__(
            orientation="vertical",
            size_hint_y=None,
            height=dp(116),
            padding=dp(10),
            spacing=dp(4),
            **kwargs,
        )
        with self.canvas.before:
            Color(*CARD)
            self.background = Rectangle(pos=self.pos, size=self.size)
        self.bind(
            pos=lambda *_: self._update_background(),
            size=lambda *_: self._update_background(),
        )
        heading = BoxLayout(size_hint_y=None, height=dp(24))
        heading.add_widget(make_label(title, size=13, bold=True))
        self.value_label = make_label(self.value_text, size=13, color=color)
        heading.add_widget(self.value_label)
        self.add_widget(heading)
        self.plot = PlotArea(plot_color=list(color))
        self.add_widget(self.plot)

    def _update_background(self):
        self.background.pos = self.pos
        self.background.size = self.size

    def update(self, values, value_text):
        self.plot.values = list(values)
        self.value_label.text = value_text


class MonitorApp(App):
    title = "HOSxP DB Monitor"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.service = MonitorService()
        self.settings = {}
        self.ignored_ips = []
        self.rows = []
        self.selected_row = None
        self.refreshing = False
        self.auto_refresh = True
        self.sort_column = "ID"
        self.sort_reverse = False
        self.history = {"write_rate": [], "active_queries": [], "connections": []}
        self.config_error = ""
        self.previous_screen = "dashboard"
        self.process_cards = {}
        self.process_order = []
        self.process_page = 0
        self.process_page_size = 20

    def build(self):
        self.root_manager = ScreenManager()
        self.dashboard = Screen(name="dashboard")
        self.connections_screen = Screen(name="connections")
        self.settings_screen = Screen(name="settings")
        self._load_config()
        self._build_dashboard()
        self._build_connections()
        self._build_settings()
        self.root_manager.add_widget(self.dashboard)
        self.root_manager.add_widget(self.connections_screen)
        self.root_manager.add_widget(self.settings_screen)
        Window.bind(on_keyboard=self._handle_back_key)
        Clock.schedule_once(lambda _dt: self._show_startup_state(), 0)
        Clock.schedule_interval(self._auto_refresh, 5)
        return self.root_manager

    @property
    def config_path(self):
        return os.path.join(self.user_data_dir, "config.ini")

    def _load_config(self):
        parser = configparser.ConfigParser()
        try:
            if os.path.exists(self.config_path):
                parser.read(self.config_path, encoding="utf-8")
                if parser.has_section("Database"):
                    section = parser["Database"]
                    self.settings = {
                        "host": section.get("host", ""),
                        "dbname": section.get("dbname", ""),
                        "user": section.get("user", ""),
                        "password": section.get("password", ""),
                        "port": section.get("port", "3306"),
                        "webhook": section.get("webhook", ""),
                    }
                    self.ignored_ips = [
                        ip.strip()
                        for ip in section.get("ignored_ips", "").split(",")
                        if ip.strip()
                    ]
        except (OSError, configparser.Error) as error:
            self.config_error = f"อ่าน config ไม่สำเร็จ: {error}"

    def _build_dashboard(self):
        layout = BoxLayout(
            orientation="vertical",
            padding=dp(12),
            spacing=dp(8),
        )
        with layout.canvas.before:
            Color(*BACKGROUND)
            layout.background = Rectangle(pos=layout.pos, size=layout.size)
        layout.bind(
            pos=lambda *_: self._update_background(layout),
            size=lambda *_: self._update_background(layout),
        )

        header = self._make_page_header("HOSxP Monitor")
        layout.add_widget(header)

        layout.add_widget(self._make_navigation_tabs("dashboard"))

        self.status_label = make_label(
            "ยังไม่ได้เชื่อมต่อฐานข้อมูล", size=12, color=MUTED
        )
        self.status_label.size_hint_y = None
        self.status_label.height = dp(24)
        layout.add_widget(self.status_label)

        content = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            spacing=dp(8),
        )
        content.bind(minimum_height=content.setter("height"))
        self.charts = {
            "write_rate": HistoryChart(
                "Disk write (MB/s)", (0.12, 0.48, 0.78, 1)
            ),
            "active_queries": HistoryChart(
                "Active queries", (0.90, 0.45, 0.12, 1)
            ),
            "connections": HistoryChart(
                "Connections", (0.12, 0.62, 0.37, 1)
            ),
        }
        for chart in self.charts.values():
            content.add_widget(chart)

        action_row = GridLayout(
            cols=2, spacing=dp(8), size_hint_y=None, height=dp(48)
        )
        action_row.add_widget(
            make_button("รีเฟรชข้อมูล", self.refresh_data)
        )
        action_row.add_widget(
            make_button("Export CSV", self.export_csv, color=(0.12, 0.58, 0.34, 1))
        )
        content.add_widget(action_row)

        auto_box = BoxLayout(
            size_hint_y=None,
            height=dp(40),
            spacing=dp(8),
            padding=(dp(6), 0),
        )
        auto_box.add_widget(make_label("Auto 5 วินาที", size=13))
        self.auto_switch = Switch(active=True)
        self.auto_switch.bind(active=self._set_auto_refresh)
        auto_box.add_widget(self.auto_switch)
        content.add_widget(auto_box)

        monitor_scroll = ScrollView(
            do_scroll_x=False,
            scroll_distance=dp(10),
        )
        monitor_scroll.add_widget(content)
        layout.add_widget(monitor_scroll)
        self.dashboard.add_widget(layout)

    def _build_connections(self):
        layout = BoxLayout(
            orientation="vertical",
            padding=dp(12),
            spacing=dp(6),
        )
        with layout.canvas.before:
            Color(*BACKGROUND)
            layout.background = Rectangle(pos=layout.pos, size=layout.size)
        layout.bind(
            pos=lambda *_: self._update_background(layout),
            size=lambda *_: self._update_background(layout),
        )

        layout.add_widget(self._make_page_header("ผู้เชื่อมต่อ"))
        layout.add_widget(self._make_navigation_tabs("connections"))

        self.process_count = make_label("ผู้เชื่อมต่อ (0)", size=15, bold=True)
        self.process_count.size_hint_y = None
        self.process_count.height = dp(26)
        layout.add_widget(self.process_count)

        actions = GridLayout(
            cols=3, spacing=dp(6), size_hint_y=None, height=dp(44)
        )
        actions.add_widget(
            make_button("รีเฟรช", self.refresh_data, height=42)
        )
        actions.add_widget(
            make_button(
                "Export CSV",
                self.export_csv,
                color=(0.12, 0.58, 0.34, 1),
                height=42,
            )
        )
        actions.add_widget(
            make_button(
                "Kill process",
                self.confirm_kill,
                color=(0.78, 0.22, 0.20, 1),
                height=42,
            )
        )
        for button in actions.children:
            button.font_size = sp(12)
        layout.add_widget(actions)

        sort_box = BoxLayout(
            size_hint_y=None, height=dp(38), spacing=dp(6)
        )
        sort_box.add_widget(make_label("เรียงตาม", size=12))
        self.sort_spinner = Spinner(
            text="ID",
            values=PROCESS_COLUMNS,
            size_hint_x=0.7,
            size_hint_y=None,
            height=dp(38),
            background_normal="",
            background_color=(0.88, 0.92, 0.96, 1),
            color=NAVY,
            font_name=THAI_FONT,
        )
        self.sort_spinner.bind(text=self._sort_changed)
        sort_box.add_widget(self.sort_spinner)
        sort_box.add_widget(
            make_button("สลับลำดับ", self.toggle_sort, height=38)
        )
        layout.add_widget(sort_box)

        copy_controls = GridLayout(
            cols=3, spacing=dp(6), size_hint_y=None, height=dp(40)
        )
        self.copy_column = Spinner(
            text="Info",
            values=PROCESS_COLUMNS,
            size_hint_y=None,
            height=dp(40),
            background_normal="",
            background_color=(0.88, 0.92, 0.96, 1),
            color=NAVY,
            font_name=THAI_FONT,
        )
        copy_controls.add_widget(self.copy_column)
        copy_controls.add_widget(
            make_button("คัดลอกช่อง", self.copy_selected_cell, height=40)
        )
        copy_controls.add_widget(
            make_button("คัดลอกแถว", self.copy_row, height=40)
        )
        layout.add_widget(copy_controls)

        page_controls = BoxLayout(
            size_hint_y=None, height=dp(38), spacing=dp(6)
        )
        self.previous_page_button = make_button(
            "ก่อนหน้า", lambda *_: self._change_process_page(-1), height=36
        )
        page_controls.add_widget(self.previous_page_button)
        self.process_page_label = make_label("หน้า 1/1", size=12)
        self.process_page_label.halign = "center"
        page_controls.add_widget(self.process_page_label)
        self.next_page_button = make_button(
            "ถัดไป", lambda *_: self._change_process_page(1), height=36
        )
        page_controls.add_widget(self.next_page_button)
        layout.add_widget(page_controls)

        self.process_list = GridLayout(
            cols=1, spacing=dp(8), size_hint_y=None, padding=(0, dp(4))
        )
        self.process_list.bind(minimum_height=self.process_list.setter("height"))
        self.process_scroll = ScrollView(
            do_scroll_x=False,
            scroll_distance=dp(10),
            scroll_timeout=120,
        )
        self.process_scroll.add_widget(self.process_list)
        layout.add_widget(self.process_scroll)
        self.connections_screen.add_widget(layout)
        self._render_processes()

    def _make_page_header(self, title):
        header = BoxLayout(
            size_hint_y=None, height=dp(42), spacing=dp(8)
        )
        header.add_widget(make_label(title, size=18, bold=True))
        header.add_widget(
            make_button("ตั้งค่า", self.open_settings, height=40)
        )
        return header

    def _make_navigation_tabs(self, active_screen):
        tabs = GridLayout(
            cols=2, spacing=dp(8), size_hint_y=None, height=dp(40)
        )
        monitor_button = make_button(
            "Monitor", self.open_dashboard, height=38
        )
        connections_button = make_button(
            "ผู้เชื่อมต่อ", self.open_connections, height=38
        )
        for name, button in (
            ("dashboard", monitor_button),
            ("connections", connections_button),
        ):
            if name != active_screen:
                button.background_color = (0.88, 0.92, 0.96, 1)
                button.color = NAVY
        tabs.add_widget(monitor_button)
        tabs.add_widget(connections_button)
        return tabs

    @staticmethod
    def _update_background(layout):
        layout.background.pos = layout.pos
        layout.background.size = layout.size

    def _build_settings(self):
        root = BoxLayout(
            orientation="vertical", padding=dp(12), spacing=dp(8)
        )
        header = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        header.add_widget(
            make_label("ตั้งค่า Database & Discord", size=16, bold=True)
        )
        back_button = make_button("กลับ", self._return_from_settings, height=42)
        back_button.size_hint_x = None
        back_button.width = dp(72)
        header.add_widget(back_button)
        root.add_widget(header)

        scroll = ScrollView(do_scroll_x=False)
        fields = GridLayout(cols=1, spacing=dp(7), size_hint_y=None)
        fields.bind(minimum_height=fields.setter("height"))
        self.config_inputs = {}
        field_definitions = (
            ("host", "Host IP"),
            ("dbname", "Database Name"),
            ("user", "Database User"),
            ("password", "Password"),
            ("port", "Port"),
            ("webhook", "Discord Webhook URL"),
        )
        for key, label in field_definitions:
            title = make_label(label, size=13, bold=True)
            title.size_hint_y = None
            title.height = dp(22)
            fields.add_widget(title)
            field = make_input(
                label,
                str(self.settings.get(key, "3306" if key == "port" else "")),
                password=key == "password",
            )
            fields.add_widget(field)
            self.config_inputs[key] = field

        ip_title = make_label("IP ที่ยกเว้นการแจ้งเตือน", size=13, bold=True)
        ip_title.size_hint_y = None
        ip_title.height = dp(26)
        fields.add_widget(ip_title)
        ip_entry_row = BoxLayout(
            size_hint_y=None, height=dp(48), spacing=dp(8)
        )
        self.new_ip_input = make_input("IP address")
        ip_entry_row.add_widget(self.new_ip_input)
        ip_entry_row.add_widget(
            make_button("เพิ่ม IP", self.add_ip, height=48)
        )
        fields.add_widget(ip_entry_row)
        fields.add_widget(
            make_button(
                "เพิ่ม IP จาก process ที่เลือก",
                self.add_selected_ip,
                color=(0.27, 0.48, 0.68, 1),
            )
        )
        self.ip_list = GridLayout(
            cols=1, spacing=dp(5), size_hint_y=None
        )
        self.ip_list.bind(minimum_height=self.ip_list.setter("height"))
        fields.add_widget(self.ip_list)
        scroll.add_widget(fields)
        root.add_widget(scroll)

        buttons = GridLayout(
            cols=2, spacing=dp(8), size_hint_y=None, height=dp(100)
        )
        buttons.add_widget(make_button("ทดสอบ DB", self.test_db))
        buttons.add_widget(make_button("ทดสอบ Webhook", self.test_webhook))
        buttons.add_widget(
            make_button("บันทึกทั้งหมด", self.save_config, color=(0.12, 0.58, 0.34, 1))
        )
        buttons.add_widget(
            make_button(
                "ยกเลิก",
                self._return_from_settings,
                color=(0.40, 0.45, 0.51, 1),
            )
        )
        root.add_widget(buttons)
        self.settings_screen.add_widget(root)
        self._render_ip_list()

    def _show_startup_state(self):
        if self.config_error:
            self.show_message("Config", self.config_error)
        if self.settings.get("webhook"):
            self._post_webhook(
                "🚀 **HOSxP DB Monitor** เริ่มต้นทำงานและเชื่อมต่อระบบแล้ว (Online)"
            )
        if not self.settings.get("host") or not self.settings.get("dbname"):
            self.status_label.text = "กรุณาตั้งค่า Database ก่อนเริ่มใช้งาน"
        else:
            self.refresh_data()

    def open_settings(self, *_args):
        self.previous_screen = self.root_manager.current
        for key, field in self.config_inputs.items():
            field.text = str(
                self.settings.get(key, "3306" if key == "port" else "")
            )
        self._render_ip_list()
        self.root_manager.current = "settings"

    def _return_from_settings(self, *_args):
        self.root_manager.current = self.previous_screen

    def open_dashboard(self, *_args):
        self.root_manager.current = "dashboard"

    def open_connections(self, *_args):
        self.root_manager.current = "connections"

    def on_back_button(self):
        if self.root_manager.current == "settings":
            self._return_from_settings()
            return True
        if self.root_manager.current == "connections":
            self.open_dashboard()
            return True
        return False

    def _handle_back_key(self, _window, key, *_args):
        if key == 27:
            return self.on_back_button()
        return False

    def on_pause(self):
        return True

    def _set_auto_refresh(self, _switch, active):
        self.auto_refresh = active

    def _auto_refresh(self, _dt):
        if self.auto_refresh and self.settings.get("host"):
            self.refresh_data()

    def _settings_from_form(self):
        settings = {
            key: field.text.strip()
            for key, field in self.config_inputs.items()
        }
        try:
            port = int(settings["port"] or "3306")
        except ValueError as error:
            raise ValueError("Port ต้องเป็นตัวเลข") from error
        if not 1 <= port <= 65535:
            raise ValueError("Port ต้องอยู่ระหว่าง 1 ถึง 65535")
        settings["port"] = str(port)
        return settings

    def save_config(self, *_args):
        try:
            self.settings = self._settings_from_form()
            parser = configparser.ConfigParser()
            parser["Database"] = {
                **self.settings,
                "ignored_ips": ",".join(self.ignored_ips),
            }
            os.makedirs(self.user_data_dir, exist_ok=True)
            with open(self.config_path, "w", encoding="utf-8") as config_file:
                parser.write(config_file)
        except (OSError, ValueError, configparser.Error) as error:
            self.show_message("บันทึกไม่สำเร็จ", str(error))
            return
        self._return_from_settings()
        self.refresh_data()
        self.show_message("สำเร็จ", "บันทึกการตั้งค่าเรียบร้อยแล้ว")

    def test_db(self, *_args):
        try:
            settings = self._settings_from_form()
        except ValueError as error:
            self.show_message("ข้อมูลไม่ถูกต้อง", str(error))
            return

        self._run_background(
            lambda: self.service.test_connection(settings),
            lambda _result: self.show_message(
                "สำเร็จ", "ทดสอบเชื่อมต่อฐานข้อมูลสำเร็จ"
            ),
            "ทดสอบ DB ไม่สำเร็จ",
        )

    def test_webhook(self, *_args):
        webhook = self.config_inputs["webhook"].text.strip()
        if not webhook:
            self.show_message("แจ้งเตือน", "กรุณากรอก Discord Webhook URL ก่อน")
            return
        self._run_background(
            lambda: self.service.send_discord_message(
                webhook, "🧪 ทดสอบการเชื่อมต่อ Discord Webhook สำเร็จ"
            ),
            lambda _result: self.show_message(
                "สำเร็จ", "ส่งข้อความทดสอบไปที่ Discord แล้ว"
            ),
            "ทดสอบ Webhook ไม่สำเร็จ",
        )

    def _run_background(
        self, operation, on_success, error_title, on_error=None
    ):
        def run():
            try:
                result = operation()
                Clock.schedule_once(
                    lambda _dt: on_success(result), 0
                )
            except Exception as error:
                error_text = str(error)
                if on_error:
                    Clock.schedule_once(
                        lambda _dt: on_error(error_text), 0
                    )
                else:
                    Clock.schedule_once(
                        lambda _dt: self.show_message(
                            error_title, error_text
                        ),
                        0,
                    )

        threading.Thread(target=run, daemon=True).start()

    def add_ip(self, *_args):
        ip = self.new_ip_input.text.strip()
        if ip and ip not in self.ignored_ips:
            self.ignored_ips.append(ip)
            self.new_ip_input.text = ""
            self._render_ip_list()

    def remove_ip(self, ip):
        if ip in self.ignored_ips:
            self.ignored_ips.remove(ip)
            self._render_ip_list()

    def _render_ip_list(self):
        if not hasattr(self, "ip_list"):
            return
        self.ip_list.clear_widgets()
        for ip in self.ignored_ips:
            row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
            row.add_widget(make_label(ip, size=13))
            row.add_widget(
                make_button(
                    "ลบ",
                    lambda _button, value=ip: self.remove_ip(value),
                    color=(0.78, 0.22, 0.20, 1),
                    height=38,
                )
            )
            self.ip_list.add_widget(row)

    def add_selected_ip(self, *_args):
        if not self.selected_row:
            self.show_message("แจ้งเตือน", "กรุณาเลือก process จาก Dashboard ก่อน")
            return
        host = str(self.selected_row.get("Host IP") or "")
        if host in ("-", "Error", ""):
            return
        client_ip = host.split(":")[0]
        if client_ip not in self.ignored_ips:
            self.ignored_ips.append(client_ip)
            self._render_ip_list()
            self.show_message("สำเร็จ", f"เพิ่ม IP {client_ip} แล้ว")
        else:
            self.show_message("แจ้งเตือน", "IP นี้อยู่ในรายการแล้ว")

    def _sort_changed(self, _spinner, column):
        self.sort_column = column
        self.process_page = 0
        self.selected_row = None
        self._render_processes()

    def toggle_sort(self, *_args):
        self.sort_reverse = not self.sort_reverse
        self.process_page = 0
        self.selected_row = None
        self._render_processes()

    def _change_process_page(self, page_delta):
        self.process_page += page_delta
        self.selected_row = None
        self._render_processes()

    def refresh_data(self, *_args):
        if self.refreshing:
            return
        if not self.settings.get("host") or not self.settings.get("dbname"):
            self.status_label.text = "กรุณาตั้งค่า Database ก่อนเริ่มใช้งาน"
            return
        self.refreshing = True
        self.status_label.text = "กำลังโหลดข้อมูล..."
        settings = dict(self.settings)
        ignored_ips = list(self.ignored_ips)

        def operation():
            return self.service.refresh(settings, ignored_ips)

        def success(result):
            self.refreshing = False
            selected_id = (
                str(self.selected_row.get("ID"))
                if self.selected_row
                else None
            )
            self.rows, metrics, alerts = result
            self.selected_row = next(
                (
                    row
                    for row in self.rows
                    if str(row.get("ID")) == selected_id
                ),
                None,
            )
            self.history["write_rate"].append(metrics["write_rate"])
            self.history["active_queries"].append(metrics["active_queries"])
            self.history["connections"].append(metrics["connections"])
            for values in self.history.values():
                del values[:-12]
            self._update_charts(metrics)
            self._render_processes()
            self.status_label.text = (
                f"อัปเดตล่าสุด {datetime.now().strftime('%H:%M:%S')}"
            )
            for alert in alerts:
                self._post_webhook(alert)

        def failure(error):
            self.refreshing = False
            self.selected_row = None
            self.rows = [
                {
                    "ID": "Error",
                    "DB User": "-",
                    "Host IP": "-",
                    "HOSxP User Name": "-",
                    "Computer Name": "-",
                    "db": "-",
                    "Command": "-",
                    "Time": "-",
                    "Info": f"เชื่อมต่อฐานข้อมูลไม่สำเร็จ: {error}",
                }
            ]
            self.status_label.text = (
                "เชื่อมต่อฐานข้อมูลไม่สำเร็จ — ดูรายละเอียดในรายการ"
            )
            self._render_processes()

        self._run_background(
            operation,
            success,
            "เชื่อมต่อฐานข้อมูลไม่สำเร็จ",
            on_error=failure,
        )

    def _update_charts(self, metrics):
        self.charts["write_rate"].update(
            self.history["write_rate"],
            f"{metrics['write_rate']:.2f} MB/s",
        )
        self.charts["active_queries"].update(
            self.history["active_queries"], str(metrics["active_queries"])
        )
        self.charts["connections"].update(
            self.history["connections"], str(metrics["connections"])
        )

    def _render_processes(self):
        rows = sort_processes(
            self.rows, self.sort_column, reverse=self.sort_reverse
        )
        self.process_count.text = f"ผู้เชื่อมต่อ ({len(rows)})"
        visible_rows, self.process_page, page_count = paginate_processes(
            rows, self.process_page, self.process_page_size
        )
        self.process_page_label.text = (
            f"หน้า {self.process_page + 1}/{page_count}"
        )
        self.previous_page_button.disabled = self.process_page == 0
        self.next_page_button.disabled = self.process_page == page_count - 1

        row_ids = [str(row.get("ID", "")) for row in visible_rows]
        if self.selected_row and str(self.selected_row.get("ID")) not in row_ids:
            self.selected_row = None
        row_id_set = set(row_ids)
        for process_id in set(self.process_cards) - row_id_set:
            self.process_list.remove_widget(
                self.process_cards.pop(process_id)
            )

        ordered_cards = []
        for row in visible_rows:
            process_id = str(row.get("ID", ""))
            card = self.process_cards.get(process_id)
            if card is None:
                card = Button(
                    size_hint_y=None,
                    height=dp(148),
                    background_normal="",
                    color=NAVY,
                    font_size=sp(12),
                    font_name=THAI_FONT,
                    halign="left",
                    valign="middle",
                    padding=(dp(12), dp(6)),
                )
                card.bind(
                    size=lambda widget, size: setattr(
                        widget, "text_size", (size[0] - dp(24), None)
                    )
                )
                card.bind(
                    on_release=lambda _button, value=process_id: (
                        self.select_process(value)
                    )
                )
                self.process_cards[process_id] = card
            card.text = (
                f"ID {row.get('ID', '-')}  ·  {row.get('Command', '-')}"
                f"  ·  {row.get('Time', '-')}s\n"
                f"IP: {row.get('Host IP', '-')}\n"
                f"DB user: {row.get('DB User', '-')}"
                f"  ·  HOSxP user: {row.get('HOSxP User Name', '-')}\n"
                f"Computer: {row.get('Computer Name', '-')}"
                f"  ·  DB: {row.get('db', '-')}\n"
                f"Info: {str(row.get('Info') or '-')[:180]}"
            )
            selected_id = (
                str(self.selected_row.get("ID"))
                if self.selected_row
                else None
            )
            card.background_color = (
                (0.84, 0.92, 0.99, 1)
                if process_id == selected_id
                else CARD
            )
            ordered_cards.append(card)

        if row_ids != self.process_order:
            scroll_y = (
                self.process_scroll.scroll_y
                if hasattr(self, "process_scroll")
                else 1
            )
            self.process_list.clear_widgets()
            for card in ordered_cards:
                self.process_list.add_widget(card)
            self.process_order = row_ids
            if hasattr(self, "process_scroll"):
                Clock.schedule_once(
                    lambda _dt, value=scroll_y: setattr(
                        self.process_scroll, "scroll_y", value
                    ),
                    0,
                )

    def select_row(self, row):
        self.selected_row = row
        self._render_processes()

    def select_process(self, process_id):
        row = next(
            (
                item
                for item in self.rows
                if str(item.get("ID")) == process_id
            ),
            None,
        )
        if row is not None:
            self.select_row(row)

    def copy_cell(self, column):
        if not self.selected_row:
            self.show_message("แจ้งเตือน", "กรุณาเลือก process ก่อน")
            return
        from kivy.core.clipboard import Clipboard

        Clipboard.copy(str(self.selected_row.get(column, "")))
        self.show_message("คัดลอกแล้ว", f"คัดลอกค่า {column} ไปยังคลิปบอร์ด")

    def copy_selected_cell(self, *_args):
        self.copy_cell(self.copy_column.text)

    def copy_row(self, *_args):
        if not self.selected_row:
            self.show_message("แจ้งเตือน", "กรุณาเลือก process ก่อน")
            return
        from kivy.core.clipboard import Clipboard

        Clipboard.copy(
            "\t".join(
                str(self.selected_row.get(column, ""))
                for column in PROCESS_COLUMNS
            )
        )
        self.show_message("คัดลอกแล้ว", "คัดลอกข้อมูลทั้งแถวไปยังคลิปบอร์ด")

    def confirm_kill(self, *_args):
        if not self.selected_row:
            self.show_message("แจ้งเตือน", "กรุณาเลือก process ที่ต้องการ Kill")
            return
        process_id = self.selected_row.get("ID")
        if process_id in ("-", "Error", "", None):
            return
        process_host = self.selected_row.get("Host IP") or "-"

        content = BoxLayout(
            orientation="vertical", padding=dp(14), spacing=dp(10)
        )
        content.add_widget(
            make_label(
                f"ยืนยัน Kill process ID {process_id}\n"
                f"จาก IP: {process_host}?",
                size=15,
                color=NAVY,
            )
        )
        actions = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        popup = Popup(
            title="ยืนยัน Kill process",
            title_font=THAI_FONT,
            content=content,
            size_hint=(0.88, None),
            height=dp(190),
        )
        actions.add_widget(
            make_button(
                "ยกเลิก",
                lambda *_: popup.dismiss(),
                color=(0.40, 0.45, 0.51, 1),
            )
        )
        actions.add_widget(
            make_button(
                "ยืนยัน",
                lambda *_: self._kill_selected(process_id, popup),
                color=(0.78, 0.22, 0.20, 1),
            )
        )
        content.add_widget(actions)
        popup.open()

    def _kill_selected(self, process_id, popup):
        popup.dismiss()
        self._run_background(
            lambda: self.service.kill_process(self.settings, process_id),
            lambda _result: (
                self.show_message("สำเร็จ", f"Kill process ID {process_id} แล้ว"),
                self.refresh_data(),
            ),
            "Kill process ไม่สำเร็จ",
        )

    def export_csv(self, *_args):
        if not self.rows:
            self.show_message("Export CSV", "ไม่มีข้อมูลสำหรับส่งออก")
            return
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(PROCESS_COLUMNS)
        for row in sort_processes(
            self.rows, self.sort_column, reverse=self.sort_reverse
        ):
            writer.writerow([row.get(column, "") for column in PROCESS_COLUMNS])
        csv_content = "\ufeff" + stream.getvalue()
        filename = f"db_processlist_{datetime.now():%Y%m%d_%H%M%S}.csv"
        if platform == "android":
            self._create_android_document(filename, csv_content)
        else:
            export_dir = os.path.join(self.user_data_dir, "exports")
            os.makedirs(export_dir, exist_ok=True)
            path = os.path.join(export_dir, filename)
            with open(path, "w", encoding="utf-8", newline="") as output:
                output.write(csv_content)
            self.show_message("Export CSV", f"บันทึกไฟล์แล้ว:\n{path}")

    def _create_android_document(self, filename, content):
        try:
            from android import activity
            from jnius import autoclass

            self.export_content = content
            self.export_request_code = 7314
            intent_class = autoclass("android.content.Intent")
            python_activity = autoclass("org.kivy.android.PythonActivity")
            intent = intent_class(intent_class.ACTION_CREATE_DOCUMENT)
            intent.addCategory(intent_class.CATEGORY_OPENABLE)
            intent.setType("text/csv")
            intent.putExtra(intent_class.EXTRA_TITLE, filename)
            activity.bind(on_activity_result=self._on_export_result)
            python_activity.mActivity.startActivityForResult(
                intent, self.export_request_code
            )
        except Exception as error:
            self.show_message("Export CSV ไม่สำเร็จ", str(error))

    def _on_export_result(self, request_code, result_code, intent):
        if request_code != getattr(self, "export_request_code", None):
            return
        from android import activity

        activity.unbind(on_activity_result=self._on_export_result)
        try:
            from jnius import autoclass

            result_ok = autoclass("android.app.Activity").RESULT_OK
            if result_code != result_ok or intent is None:
                return
            python_activity = autoclass("org.kivy.android.PythonActivity")
            writer_class = autoclass("java.io.OutputStreamWriter")
            uri = intent.getData()
            output = python_activity.mActivity.getContentResolver().openOutputStream(
                uri
            )
            writer = writer_class(output, "UTF-8")
            writer.write(self.export_content)
            writer.flush()
            writer.close()
            self.show_message("สำเร็จ", "ส่งออกไฟล์ CSV เรียบร้อยแล้ว")
        except Exception as error:
            self.show_message("Export CSV ไม่สำเร็จ", str(error))

    def _post_webhook(self, message):
        webhook = self.settings.get("webhook", "")
        if not webhook:
            return

        def send():
            try:
                self.service.send_discord_message(webhook, message)
            except Exception as error:
                error_text = str(error)
                Clock.schedule_once(
                    lambda _dt: self._set_status(
                        f"ส่ง Discord ไม่สำเร็จ: {error_text}"
                    ),
                    0,
                )

        threading.Thread(target=send, daemon=True).start()

    def _set_status(self, message):
        self.status_label.text = message

    @staticmethod
    def show_message(title, message):
        label = make_label(message, size=14)
        label.padding = (dp(16), dp(12))
        popup = Popup(
            title=title,
            title_font=THAI_FONT,
            content=label,
            size_hint=(0.88, None),
            height=dp(180),
        )
        label.bind(on_touch_down=lambda *_: popup.dismiss())
        popup.open()


if __name__ == "__main__":
    MonitorApp().run()
