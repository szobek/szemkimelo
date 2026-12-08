"""Szemkímélő – 20-20-20 emlékeztető Windowsra.

Szabály: 20 percenként nézz 20 másodpercig kb. 6 méterre (20 láb) lévő dolgot.
Az app a tálcán fut, és a beállított időnként szünet-ablakot jelenít meg.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import queue
import sys
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import pystray
from PIL import Image, ImageDraw

from worklog import WorkLog
from worklog_ui import WorkLogWindow
from tasks import TaskList
from tasks_ui import TasksWindow

try:
    import winreg
except ImportError:  # nem Windows – csak a fejlesztéshez
    winreg = None

APP_NAME = "Szemkímélő"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Szemkimelo"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Szemkimelo")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
WORKLOG_PATH = os.path.join(CONFIG_DIR, "worklog.json")
TASKS_PATH = os.path.join(CONFIG_DIR, "tasks.json")

DEFAULTS = {
    "work_minutes": 20,
    "break_seconds": 20,
    "fullscreen": True,
    "autostart": False,
    "lunch_enabled": True,
    "lunch_time": "12:00",
    "workday_end_enabled": True,
    "workday_end_time": "17:00",
    "water_enabled": True,
    "water_minutes": 60,
    "sound_enabled": True,
    "daily_target_enabled": True,
    "daily_target_hours": 8.0,
    "quiet_enabled": False,
    "quiet_start": "10:00",
    "quiet_end": "11:00",
}


def parse_hhmm(text: str, default: tuple[int, int] = (12, 0)) -> tuple[int, int]:
    try:
        h, m = str(text).split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except ValueError:
        pass
    return default


def minutes_of_day(h: int, m: int) -> int:
    return h * 60 + m


def in_quiet_hours(cfg: dict, now: datetime | None = None) -> bool:
    """True, ha a csendes órák ablakában vagyunk (éjfélen átnyúló tartományt is kezel)."""
    if not cfg.get("quiet_enabled"):
        return False
    now = datetime.now() if now is None else now
    sh, sm = parse_hhmm(cfg.get("quiet_start", "10:00"), (10, 0))
    eh, em = parse_hhmm(cfg.get("quiet_end", "11:00"), (11, 0))
    start, end = minutes_of_day(sh, sm), minutes_of_day(eh, em)
    cur = minutes_of_day(now.hour, now.minute)
    if start == end:
        return False
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end

# Színek
IDLE_RESET_SECS = 300  # ennyi bevitel nélküli idő után számít "elment a gép mellől"-nek
OVERLAY_BG = "#050a14"
BG = "#14213d"
FG = "#ffffff"
ACCENT = "#4cc9f0"
MUTED = "#a9b4c9"


# ---------------------------------------------------------------- konfiguráció
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- Windows segéd
SHOW_EVENT_NAME = "Local\\SzemkimeloShow"


def single_instance() -> bool:
    """False, ha az app már fut; ilyenkor jelezzük a futó példánynak, hogy mutassa magát."""
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW(None, False, "Local\\SzemkimeloApp")
    if k32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
        return True
    handle = k32.OpenEventW(0x0002, False, SHOW_EVENT_NAME)  # EVENT_MODIFY_STATE
    if handle:
        k32.SetEvent(handle)
        k32.CloseHandle(handle)
    return False


def watch_show_event(callback) -> None:
    """Háttérszál: minden újraindítási kísérletnél meghívja a callbacket."""
    import threading

    k32 = ctypes.windll.kernel32
    handle = k32.CreateEventW(None, False, False, SHOW_EVENT_NAME)

    def loop() -> None:
        while True:
            if k32.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
                callback()

    threading.Thread(target=loop, daemon=True).start()


def idle_seconds() -> float:
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    # Mindkét érték 32 bites előjel nélküli ezredmásodperc (kb. 49 naponként túlcsordul).
    millis = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
    return millis / 1000.0


def autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    return f'"{pythonw}" "{os.path.abspath(__file__)}" --background'


def set_autostart(enabled: bool) -> None:
    if winreg is None:
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


def blend(c1: str, c2: str, k: float) -> str:
    """Két #rrggbb szín keverése (k=0 -> c1, k=1 -> c2)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(a, b))


# ---------------------------------------------------------------- tálca ikon
def make_icon(color: str = "#4cc9f0") -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 14, 62, 50), fill="#ffffff", outline="#14213d", width=3)  # szem
    d.ellipse((20, 16, 44, 48), fill=color, outline="#14213d", width=2)  # írisz
    d.ellipse((26, 24, 38, 40), fill="#14213d")  # pupilla
    d.ellipse((30, 26, 34, 30), fill="#ffffff")  # fény
    return img


def fmt(seconds: float) -> str:
    seconds = max(0, int(seconds + 0.999))
    m, s = divmod(seconds, 60)
    return f"{m}:{s:02d}"


# ---------------------------------------------------------------- az alkalmazás
class App:
    def __init__(self, background: bool = False) -> None:
        self.cfg = load_config()
        self.main_win: tk.Toplevel | None = None
        self.events: queue.Queue[str] = queue.Queue()
        self._main_text = ""
        self._pause_text = ""
        self._icon_title = ""

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)

        self.state = "working"  # working | paused | break
        self.next_break = time.monotonic() + self.work_secs
        self.next_water = time.monotonic() + self.water_secs
        self.lunch_done_date = None
        self.workday_end_done_date = None
        self.daily_target_done_date = None
        self.reminder_win: tk.Toplevel | None = None
        self.paused_remaining = 0.0
        self.break_end = 0.0
        self.break_win: tk.Toplevel | None = None
        self.overlay_win: tk.Toplevel | None = None
        self.settings_win: tk.Toplevel | None = None
        self.worklog = WorkLog(WORKLOG_PATH)
        self.worklog_win: WorkLogWindow | None = None
        self.tasks = TaskList(TASKS_PATH)
        self.tasks_win: TasksWindow | None = None

        self.icon = pystray.Icon(
            "szemkimelo", make_icon(), APP_NAME, menu=self.build_menu()
        )
        self.icon.run_detached()
        watch_show_event(lambda: self.events.put("show"))

        if not background:
            self.show_main()
        else:
            self.notify("Az app a tálcán fut. Kattints az ikonra a megnyitáshoz.")

        self.root.after(250, self.tick)

    def notify(self, text: str) -> None:
        try:
            self.icon.notify(text, APP_NAME)
        except Exception:
            pass

    # ---- főablak
    def show_main(self) -> None:
        if self.main_win is not None:
            self.main_win.deiconify()
            self.main_win.lift()
            self.main_win.attributes("-topmost", True)
            self.main_win.after(300, lambda: self.main_win and self.main_win.attributes("-topmost", False))
            self.main_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        self.main_win = win
        win.title(APP_NAME)
        win.resizable(False, False)
        win.configure(bg=BG)
        w, h = 400, 378
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.attributes("-topmost", True)
        win.after(300, lambda: win.attributes("-topmost", False))

        tk.Label(win, text="👀  Szemkímélő", font=("Segoe UI", 20, "bold"),
                 bg=BG, fg=FG).pack(pady=(22, 2))
        tk.Label(win, text="20-20-20 szabály", font=("Segoe UI", 10),
                 bg=BG, fg=MUTED).pack()
        tk.Label(win, text="Következő szünet:", font=("Segoe UI", 11),
                 bg=BG, fg=MUTED).pack(pady=(16, 0))
        self.main_time = tk.Label(win, text="", font=("Segoe UI", 38, "bold"),
                                  bg=BG, fg=ACCENT)
        self.main_time.pack()

        def btn(text, cmd, parent):
            b = tk.Button(parent, text=text, command=cmd, font=("Segoe UI", 10), bg="#22345c",
                          fg=FG, activebackground="#2c4378", activeforeground=FG,
                          relief="flat", padx=12, pady=5)
            b.pack(side="left", padx=4)
            return b

        row1 = tk.Frame(win, bg=BG)
        row1.pack(pady=(14, 4))
        btn("Szünet most", lambda: self.events.put("break_now"), row1)
        self.pause_btn = btn("Szüneteltetés", lambda: self.events.put("toggle_pause"), row1)
        row2 = tk.Frame(win, bg=BG)
        row2.pack(pady=4)
        btn("Beállítások", lambda: self.events.put("settings"), row2)
        btn("Elrejtés a tálcára", self.hide_main, row2)
        btn("Kilépés", lambda: self.events.put("quit"), row2)
        row3 = tk.Frame(win, bg=BG)
        row3.pack(pady=4)
        self.worklog_btn = btn("⏱ Munkaidő", lambda: self.events.put("worklog"), row3)
        self.tasks_btn = btn("✅ Teendők", lambda: self.events.put("tasks"), row3)

        tk.Label(win, text="Bezárás (X) = a tálcán fut tovább.", font=("Segoe UI", 9),
                 bg=BG, fg=MUTED).pack(pady=(10, 0))
        win.protocol("WM_DELETE_WINDOW", self.hide_main)
        self.update_main()

    def hide_main(self) -> None:
        if self.main_win is not None:
            self.main_win.withdraw()

    def update_main(self) -> None:
        if self.main_win is None or self.main_win.state() == "withdrawn":
            return  # rejtett ablakot nem frissítünk
        if self.state == "break":
            text = "szünet…"
        else:
            text = fmt(self.paused_remaining if self.state == "paused"
                       else self.next_break - time.monotonic())
        # Csak változáskor írjuk át a feliratokat (a tick negyedmásodpercenként fut).
        if text != self._main_text:
            self._main_text = text
            self.main_time.config(text=text)
        pause_text = "Folytatás" if self.state == "paused" else "Szüneteltetés"
        if pause_text != self._pause_text:
            self._pause_text = pause_text
            self.pause_btn.config(text=pause_text)

    # ---- beállítások
    @property
    def work_secs(self) -> int:
        return int(self.cfg["work_minutes"]) * 60

    @property
    def break_secs(self) -> int:
        return int(self.cfg["break_seconds"])

    @property
    def water_secs(self) -> int:
        return int(self.cfg["water_minutes"]) * 60

    # ---- tálca menü (a pystray saját szálán fut, ezért csak sorba teszünk)
    def build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: f"Következő szünet: {self.remaining_text()}",
                None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Megnyitás", lambda: self.events.put("show"), default=True),
            pystray.MenuItem("Szünet most", lambda: self.events.put("break_now")),
            pystray.MenuItem(
                lambda item: "Folytatás" if self.state == "paused" else "Szüneteltetés",
                lambda: self.events.put("toggle_pause"),
            ),
            pystray.MenuItem("Időzítő újraindítása", lambda: self.events.put("reset")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Munkaidő…", lambda: self.events.put("worklog")),
            pystray.MenuItem("Teendők…", lambda: self.events.put("tasks")),
            pystray.MenuItem("Beállítások…", lambda: self.events.put("settings")),
            pystray.MenuItem("Kilépés", lambda: self.events.put("quit")),
        )

    def remaining_text(self) -> str:
        if self.state == "paused":
            return f"{fmt(self.paused_remaining)} (szüneteltetve)"
        if self.state == "break":
            return "szünet folyamatban"
        return fmt(self.next_break - time.monotonic())

    # ---- főciklus
    def tick(self) -> None:
        try:
            while True:
                self.handle(self.events.get_nowait())
        except queue.Empty:
            pass

        now = time.monotonic()
        if self.state == "working":
            # Ha a felhasználó elment a gép mellől (hosszú ideje nincs bevitel), az
            # már pihenésnek számít, ezért nullázunk. Olvasás/videó közben a bevitel
            # szünetelhet, ezért ez a küszöb jóval hosszabb a szünetnél.
            if idle_seconds() >= IDLE_RESET_SECS:
                self.next_break = now + self.work_secs
            elif now >= self.next_break and not in_quiet_hours(self.cfg):
                self.start_break()
        elif self.state == "break":
            self.update_break(now)

        if self.state != "break":
            self.check_reminders(now)
            self.check_daily_target()

        title = f"{APP_NAME} – {self.remaining_text()}"
        if title != self._icon_title:  # a tálcaikon címét csak változáskor frissítjük
            self._icon_title = title
            self.icon.title = title
        self.update_main()
        self.worklog.beat()
        if self.worklog_win is not None:
            self.worklog_win.update()
        if self.tasks_win is not None:
            self.tasks_win.update()
        self.root.after(80 if self.state == "break" else 250, self.tick)

    def check_reminders(self, now: float) -> None:
        if self.reminder_win is not None:
            return
        if in_quiet_hours(self.cfg):
            return
        today = datetime.now()
        # Ebéd: a beállított időponttól számított 30 percen belül, naponta egyszer.
        if self.cfg["lunch_enabled"]:
            lh, lm = parse_hhmm(self.cfg["lunch_time"])
            since = (today.hour * 60 + today.minute) - (lh * 60 + lm)
            if 0 <= since < 30 and self.lunch_done_date != today.date():
                self.lunch_done_date = today.date()
                self.show_reminder("lunch")
                return
        # Munkaidő vége: ugyanez a 30 perces ablak, naponta egyszer.
        if self.cfg.get("workday_end_enabled", True):
            wh, wm = parse_hhmm(self.cfg.get("workday_end_time", "17:00"), (17, 0))
            since = (today.hour * 60 + today.minute) - (wh * 60 + wm)
            if 0 <= since < 30 and self.workday_end_done_date != today.date():
                self.workday_end_done_date = today.date()
                self.show_reminder("workday")
                return
        # Ivás: csak munka közben, és ha éppen nem állt fel a gép mellől.
        if (self.cfg["water_enabled"] and self.state == "working"
                and now >= self.next_water and idle_seconds() < IDLE_RESET_SECS):
            self.next_water = now + self.water_secs
            self.show_reminder("water")

    def check_daily_target(self) -> None:
        if self.reminder_win is not None or not self.cfg.get("daily_target_enabled", True):
            return
        if in_quiet_hours(self.cfg):
            return
        today = datetime.now().date()
        if self.daily_target_done_date == today:
            return
        try:
            hours = float(self.cfg.get("daily_target_hours", 8))
        except (TypeError, ValueError):
            hours = 8.0
        if hours <= 0:
            return
        total = self.worklog.day_total(today)
        if self.worklog.state != "idle":
            total += int(self.worklog.elapsed())
        if total >= int(hours * 3600):
            self.daily_target_done_date = today
            self.show_reminder("target")

    REMINDERS = {
        "lunch": ("🍽️", "Ebédidő!", "Állj fel, egyél valami jót,\nés pihentesd a szemed is.", "#ff9f1c"),
        "workday": ("🕔", "Munkaidő vége!", "Letelt a beállított munkaidő.\nIdeje lezárni a napot.", "#e63946"),
        "target": ("🎯", "Napi cél elérve!", "Megvan a beállított napi munkaidő-cél.\nSzép munka!", "#06d6a0"),
        "water": ("💧", "Igyál egy pohár vizet!", "Frissítsd fel magad,\nés mozgasd meg a nyakad.", "#4cc9f0"),
    }

    def show_reminder(self, kind: str) -> None:
        self.close_reminder()
        emoji, title, text, color = self.REMINDERS[kind]

        win = tk.Toplevel(self.root)
        self.reminder_win = win
        win.overrideredirect(True)
        win.withdraw()
        win.attributes("-topmost", True)
        win.configure(bg=color)
        inner = tk.Frame(win, bg=BG)
        inner.pack(padx=5, pady=5)

        big = kind in ("lunch", "workday", "target")
        tk.Label(inner, text=emoji, font=("Segoe UI Emoji", 44 if big else 32), bg=BG, fg=FG).pack(
            padx=50, pady=(22 if big else 14, 0))
        tk.Label(inner, text=title, font=("Segoe UI", 28 if big else 18, "bold"), bg=BG, fg=FG).pack(
            padx=30, pady=(6, 4))
        tk.Label(inner, text=text, font=("Segoe UI", 15 if big else 11), bg=BG, fg=MUTED,
                 justify="center").pack(padx=30)

        row = tk.Frame(inner, bg=BG)
        row.pack(pady=(14, 20 if big else 14))

        def mkbtn(label, cmd):
            tk.Button(row, text=label, command=cmd, font=("Segoe UI", 11), bg="#22345c", fg=FG,
                      activebackground="#2c4378", activeforeground=FG, relief="flat",
                      padx=16, pady=5).pack(side="left", padx=5)

        mkbtn("Rendben", self.close_reminder)
        if kind == "lunch":
            mkbtn("Később (10 perc)", lambda: self.snooze_reminder("lunch"))
        elif kind == "workday":
            mkbtn("Később (10 perc)", lambda: self.snooze_reminder("workday"))
        win.bind("<Escape>", lambda e: self.close_reminder())

        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if big:   # ebéd / munkaidő vége / napi cél: képernyő közepén
            x, y = (sw - w) // 2, (sh - h) // 2
        else:     # ivás: jobb alsó sarokban, a tálca felett
            x, y = sw - w - 30, sh - h - 90
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.deiconify()
        win.lift()
        self.play_signal()
        self.notify(title)

        started = time.monotonic()

        def pulse() -> None:
            if self.reminder_win is not win:
                return
            k = (math.sin((time.monotonic() - started) * 4) + 1) / 2
            win.config(bg=blend(color, "#ffffff", k * 0.7))
            win.after(80, pulse)

        pulse()
        if kind == "water":  # az ivás emlékeztető magától eltűnik
            win.after(25000, lambda: self.close_reminder() if self.reminder_win is win else None)

    def close_reminder(self) -> None:
        if self.reminder_win is not None:
            win, self.reminder_win = self.reminder_win, None
            win.destroy()

    def play_signal(self) -> None:
        if not self.cfg.get("sound_enabled", True):
            return
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass

    def snooze_reminder(self, kind: str) -> None:
        self.close_reminder()
        self.root.after(10 * 60 * 1000, lambda: self.events.put(f"reminder:{kind}"))

    def handle(self, event: str) -> None:
        if event.startswith("reminder:"):
            if self.state != "break":
                self.show_reminder(event.split(":", 1)[1])
        elif event == "show":
            self.show_main()
        elif event == "break_now":
            if self.state != "break":
                self.start_break()
        elif event == "toggle_pause":
            self.toggle_pause()
        elif event == "reset":
            if self.state == "break":
                self.end_break()
            else:
                self.state = "working"
                self.next_break = time.monotonic() + self.work_secs
        elif event == "settings":
            self.open_settings()
        elif event == "worklog":
            self.open_worklog()
        elif event == "tasks":
            self.open_tasks()
        elif event == "quit":
            self.quit()

    def toggle_pause(self) -> None:
        if self.state == "paused":
            self.state = "working"
            self.next_break = time.monotonic() + self.paused_remaining
        elif self.state == "working":
            self.paused_remaining = self.next_break - time.monotonic()
            self.state = "paused"

    # ---- szünet ablak
    def start_break(self) -> None:
        self.close_reminder()
        self.state = "break"
        self.break_end = time.monotonic() + self.break_secs

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()

        # 1) Sötétítő réteg az összes monitoron (áttetsző).
        self.overlay_win = None
        if self.cfg["fullscreen"]:
            u32 = ctypes.windll.user32
            vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
            vw, vh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
            ov = tk.Toplevel(self.root)
            ov.overrideredirect(True)
            ov.attributes("-topmost", True)
            ov.attributes("-alpha", 0.85)
            ov.configure(bg=OVERLAY_BG)
            ov.geometry(f"{vw}x{vh}{vx:+d}{vy:+d}")
            ov.bind("<Escape>", lambda e: self.end_break())
            self.overlay_win = ov

        # 2) Átlátszatlan kártya az elsődleges monitor közepén; a keret pulzál.
        win = tk.Toplevel(self.root)
        self.break_win = win
        win.overrideredirect(True)
        win.withdraw()  # amíg nincs a helyén, ne villanjon fel a bal felső sarokban
        win.attributes("-topmost", True)
        win.configure(bg=ACCENT)
        self.card = tk.Frame(win, bg=BG)
        self.card.pack(padx=5, pady=5)
        card = self.card

        mins = int(self.cfg["work_minutes"])
        tk.Label(card, text="👀", font=("Segoe UI Emoji", 48), bg=BG, fg=FG).pack(
            padx=60, pady=(26, 0))
        tk.Label(card, text=f"Letelt a {mins} perc!", font=("Segoe UI", 34, "bold"),
                 bg=BG, fg=FG).pack(pady=(8, 6), padx=40)
        tk.Label(card, text="Nézz egy ~6 méterre lévő dologra,\nés pislogj néhányat.",
                 font=("Segoe UI", 18), bg=BG, fg=MUTED, justify="center").pack()

        self.count_label = tk.Label(card, text=str(self.break_secs),
                                    font=("Segoe UI", 96, "bold"), bg=BG, fg=ACCENT)
        self.count_label.pack(pady=(10, 4))

        style = ttk.Style(win)
        style.theme_use("clam")
        style.configure("Eye.Horizontal.TProgressbar", troughcolor="#22345c",
                        background=ACCENT, bordercolor=BG, lightcolor=ACCENT, darkcolor=ACCENT)
        self.progress = ttk.Progressbar(card, style="Eye.Horizontal.TProgressbar",
                                        length=400, maximum=self.break_secs)
        self.progress.pack(pady=(0, 18), padx=40)

        btns = tk.Frame(card, bg=BG)
        btns.pack(pady=(0, 28))
        tk.Button(btns, text="Kihagyom (Esc)", font=("Segoe UI", 11), bg="#22345c", fg=FG,
                  activebackground="#2c4378", activeforeground=FG, relief="flat",
                  padx=18, pady=6, command=lambda: self.end_break()).pack(side="left", padx=6)
        tk.Button(btns, text="+5 perc", font=("Segoe UI", 11), bg="#22345c", fg=FG,
                  activebackground="#2c4378", activeforeground=FG, relief="flat",
                  padx=18, pady=6, command=lambda: self.snooze_break(5)).pack(side="left", padx=6)
        win.bind("<Escape>", lambda e: self.end_break())
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.deiconify()
        win.lift()
        win.focus_force()
        self.play_signal()
        self.notify(f"Letelt a {mins} perc!")
        self.update_break(time.monotonic())

    def update_break(self, now: float) -> None:
        remaining = self.break_end - now
        if remaining <= 0:
            self.end_break()
            return
        if self.break_win is not None:
            self.count_label.config(text=str(int(remaining + 0.999)))
            self.progress["value"] = self.break_secs - remaining
            # Pulzáló keret és szám: a figyelemfelkeltéshez.
            k = (math.sin(now * 5) + 1) / 2
            color = blend("#14213d", "#ffd166", k)
            self.break_win.config(bg=color)
            self.count_label.config(fg=blend(ACCENT, "#ffffff", k))

    def _close_break_windows(self) -> None:
        if self.overlay_win is not None:
            self.overlay_win.destroy()
            self.overlay_win = None
        if self.break_win is not None:
            self.break_win.destroy()
            self.break_win = None

    def end_break(self) -> None:
        self._close_break_windows()
        self.state = "working"
        self.next_break = time.monotonic() + self.work_secs

    def snooze_break(self, minutes: int = 5) -> None:
        """A szünetet elhalasztja: bezárja az ablakot, és N perc múlva újra jelez."""
        self._close_break_windows()
        self.state = "working"
        self.next_break = time.monotonic() + max(1, minutes) * 60

    # ---- beállítások ablak
    def open_settings(self) -> None:
        if self.settings_win is not None:
            self.settings_win.lift()
            self.settings_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title(f"{APP_NAME} – Beállítások")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        pad = {"padx": 14, "pady": 6}

        frm = ttk.Frame(win, padding=10)
        frm.pack()

        work_var = tk.IntVar(value=self.cfg["work_minutes"])
        break_var = tk.IntVar(value=self.cfg["break_seconds"])
        full_var = tk.BooleanVar(value=self.cfg["fullscreen"])
        sound_var = tk.BooleanVar(value=self.cfg.get("sound_enabled", True))
        auto_var = tk.BooleanVar(value=self.cfg["autostart"])
        target_en = tk.BooleanVar(value=self.cfg.get("daily_target_enabled", True))
        target_h = tk.DoubleVar(value=float(self.cfg.get("daily_target_hours", 8)))
        quiet_en = tk.BooleanVar(value=self.cfg.get("quiet_enabled", False))

        def time_row(row: int, label: str, en_var, h_var, m_var) -> None:
            ttk.Checkbutton(frm, text=label, variable=en_var).grid(row=row, column=0, sticky="w", **pad)
            tf = ttk.Frame(frm)
            tf.grid(row=row, column=1, **pad)
            ttk.Spinbox(tf, from_=0, to=23, width=3, format="%02.0f", wrap=True,
                        textvariable=h_var).pack(side="left")
            ttk.Label(tf, text=":").pack(side="left")
            ttk.Spinbox(tf, from_=0, to=59, width=3, format="%02.0f", wrap=True,
                        textvariable=m_var).pack(side="left")

        ttk.Label(frm, text="Munka időtartam (perc):").grid(row=0, column=0, sticky="w", **pad)
        ttk.Spinbox(frm, from_=1, to=180, width=6, textvariable=work_var).grid(row=0, column=1, **pad)
        ttk.Label(frm, text="Szünet hossza (másodperc):").grid(row=1, column=0, sticky="w", **pad)
        ttk.Spinbox(frm, from_=5, to=300, width=6, textvariable=break_var).grid(row=1, column=1, **pad)
        ttk.Checkbutton(frm, text="Teljes képernyős figyelmeztetés", variable=full_var).grid(
            row=2, column=0, columnspan=2, sticky="w", **pad)
        ttk.Checkbutton(frm, text="Hangjelzés (szünet és emlékeztetők)", variable=sound_var).grid(
            row=3, column=0, columnspan=2, sticky="w", **pad)

        ttk.Separator(frm).grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=4)

        lh, lm = parse_hhmm(self.cfg["lunch_time"])
        lunch_en = tk.BooleanVar(value=self.cfg["lunch_enabled"])
        lunch_h = tk.StringVar(value=f"{lh:02d}")
        lunch_m = tk.StringVar(value=f"{lm:02d}")
        time_row(5, "Ebéd emlékeztető", lunch_en, lunch_h, lunch_m)

        wh, wm = parse_hhmm(self.cfg.get("workday_end_time", "17:00"), (17, 0))
        workday_en = tk.BooleanVar(value=self.cfg.get("workday_end_enabled", True))
        workday_h = tk.StringVar(value=f"{wh:02d}")
        workday_m = tk.StringVar(value=f"{wm:02d}")
        time_row(6, "Munkaidő vége emlékeztető", workday_en, workday_h, workday_m)

        qsh, qsm = parse_hhmm(self.cfg.get("quiet_start", "10:00"), (10, 0))
        qeh, qem = parse_hhmm(self.cfg.get("quiet_end", "11:00"), (11, 0))
        quiet_sh = tk.StringVar(value=f"{qsh:02d}")
        quiet_sm = tk.StringVar(value=f"{qsm:02d}")
        quiet_eh = tk.StringVar(value=f"{qeh:02d}")
        quiet_em = tk.StringVar(value=f"{qem:02d}")
        ttk.Checkbutton(frm, text="Csendes órák (ne zavarj)", variable=quiet_en).grid(
            row=7, column=0, sticky="w", **pad)
        qfrm = ttk.Frame(frm)
        qfrm.grid(row=7, column=1, **pad)
        for v in (quiet_sh,):
            ttk.Spinbox(qfrm, from_=0, to=23, width=3, format="%02.0f", wrap=True,
                        textvariable=v).pack(side="left")
        ttk.Label(qfrm, text=":").pack(side="left")
        ttk.Spinbox(qfrm, from_=0, to=59, width=3, format="%02.0f", wrap=True,
                    textvariable=quiet_sm).pack(side="left")
        ttk.Label(qfrm, text="–").pack(side="left", padx=4)
        ttk.Spinbox(qfrm, from_=0, to=23, width=3, format="%02.0f", wrap=True,
                    textvariable=quiet_eh).pack(side="left")
        ttk.Label(qfrm, text=":").pack(side="left")
        ttk.Spinbox(qfrm, from_=0, to=59, width=3, format="%02.0f", wrap=True,
                    textvariable=quiet_em).pack(side="left")

        water_en = tk.BooleanVar(value=self.cfg["water_enabled"])
        water_min = tk.IntVar(value=self.cfg["water_minutes"])
        ttk.Checkbutton(frm, text="Ivás emlékeztető (percenként):", variable=water_en).grid(
            row=8, column=0, sticky="w", **pad)
        ttk.Spinbox(frm, from_=15, to=240, increment=15, width=6,
                    textvariable=water_min).grid(row=8, column=1, **pad)

        ttk.Separator(frm).grid(row=9, column=0, columnspan=2, sticky="ew", padx=14, pady=4)
        ttk.Checkbutton(frm, text="Napi munkaidő-cél (óra):", variable=target_en).grid(
            row=10, column=0, sticky="w", **pad)
        ttk.Spinbox(frm, from_=1, to=16, increment=0.5, width=6,
                    textvariable=target_h).grid(row=10, column=1, **pad)

        ttk.Separator(frm).grid(row=11, column=0, columnspan=2, sticky="ew", padx=14, pady=4)
        ttk.Checkbutton(frm, text="Indítás a Windows-szal", variable=auto_var).grid(
            row=12, column=0, columnspan=2, sticky="w", **pad)

        def close() -> None:
            self.settings_win = None
            win.destroy()

        def save() -> None:
            try:
                work = max(1, min(180, int(work_var.get())))
                brk = max(5, min(300, int(break_var.get())))
                water = max(15, min(240, int(water_min.get())))
                lunch_hour = max(0, min(23, int(lunch_h.get())))
                lunch_min = max(0, min(59, int(lunch_m.get())))
                workday_hour = max(0, min(23, int(workday_h.get())))
                workday_min = max(0, min(59, int(workday_m.get())))
                quiet_s_h = max(0, min(23, int(quiet_sh.get())))
                quiet_s_m = max(0, min(59, int(quiet_sm.get())))
                quiet_e_h = max(0, min(23, int(quiet_eh.get())))
                quiet_e_m = max(0, min(59, int(quiet_em.get())))
                target = max(0.5, min(16.0, float(target_h.get())))
            except (tk.TclError, ValueError):
                return
            changed = work != self.cfg["work_minutes"]
            water_changed = water != self.cfg["water_minutes"]
            old_lunch = self.cfg["lunch_time"]
            old_workday = self.cfg.get("workday_end_time", "17:00")
            old_target = float(self.cfg.get("daily_target_hours", 8))
            old_target_en = bool(self.cfg.get("daily_target_enabled", True))
            self.cfg.update(work_minutes=work, break_seconds=brk,
                            fullscreen=bool(full_var.get()), autostart=bool(auto_var.get()),
                            sound_enabled=bool(sound_var.get()),
                            lunch_enabled=bool(lunch_en.get()),
                            lunch_time=f"{lunch_hour:02d}:{lunch_min:02d}",
                            workday_end_enabled=bool(workday_en.get()),
                            workday_end_time=f"{workday_hour:02d}:{workday_min:02d}",
                            quiet_enabled=bool(quiet_en.get()),
                            quiet_start=f"{quiet_s_h:02d}:{quiet_s_m:02d}",
                            quiet_end=f"{quiet_e_h:02d}:{quiet_e_m:02d}",
                            daily_target_enabled=bool(target_en.get()),
                            daily_target_hours=target,
                            water_enabled=bool(water_en.get()), water_minutes=water)
            if water_changed:
                self.next_water = time.monotonic() + self.water_secs
            if self.cfg["lunch_time"] != old_lunch:
                self.lunch_done_date = None
            if self.cfg["workday_end_time"] != old_workday:
                self.workday_end_done_date = None
            if abs(target - old_target) > 0.01 or bool(target_en.get()) != old_target_en:
                self.daily_target_done_date = None
            save_config(self.cfg)
            try:
                set_autostart(self.cfg["autostart"])
            except OSError:
                pass
            if changed and self.state == "working":
                self.next_break = time.monotonic() + self.work_secs
            close()

        btns = ttk.Frame(frm)
        btns.grid(row=13, column=0, columnspan=2, pady=(10, 0))
        ttk.Button(btns, text="Mentés", command=save).pack(side="left", padx=4)
        ttk.Button(btns, text="Mégse", command=close).pack(side="left", padx=4)
        win.protocol("WM_DELETE_WINDOW", close)

    # ---- munkaidő-stopper
    def open_worklog(self) -> None:
        if self.worklog_win is not None:
            self.worklog_win.show()
            return
        colors = {"bg": BG, "fg": FG, "accent": ACCENT, "muted": MUTED}

        def target_info():
            enabled = bool(self.cfg.get("daily_target_enabled", True))
            try:
                hours = float(self.cfg.get("daily_target_hours", 8))
            except (TypeError, ValueError):
                hours = 8.0
            return enabled, hours

        self.worklog_win = WorkLogWindow(
            self.root, self.worklog, colors, self._worklog_closed, self.tasks, target_info
        )
        self.worklog_win.show()

    def _worklog_closed(self) -> None:
        self.worklog_win = None

    # ---- teendők
    def open_tasks(self) -> None:
        if self.tasks_win is not None:
            self.tasks_win.show()
            return
        colors = {"bg": BG, "fg": FG, "accent": ACCENT, "muted": MUTED}
        self.tasks_win = TasksWindow(self.root, self.tasks, colors, self._tasks_closed)
        self.tasks_win.show()

    def _tasks_closed(self) -> None:
        self.tasks_win = None

    def quit(self) -> None:
        self.worklog.pause()  # kilépéskor a futó mérés szünetel (a következő indításkor folytatható)
        self.icon.stop()
        self.root.quit()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    if not single_instance():
        return
    App(background="--background" in sys.argv).run()


if __name__ == "__main__":
    main()
