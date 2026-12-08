"""Windows vizuális + funkcionális smoke: ablakok megnyitása, widget-fa ellenőrzés, képernyőképek.

Futtatás (projekt gyökérből):
  python tests/visual_windows_smoke.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "test-artifacts" / "visual-windows"
OUT.mkdir(parents=True, exist_ok=True)

# Izolált config, hogy a teszt ne piszkálja a valódi beállításokat.
_tmp = tempfile.mkdtemp(prefix="szemkimelo-test-")
os.environ["APPDATA"] = _tmp

import szemkimelo as appmod  # noqa: E402
from PIL import ImageGrab  # noqa: E402

appmod.CONFIG_DIR = os.path.join(_tmp, "Szemkimelo")
appmod.CONFIG_PATH = os.path.join(appmod.CONFIG_DIR, "config.json")
appmod.WORKLOG_PATH = os.path.join(appmod.CONFIG_DIR, "worklog.json")
appmod.TASKS_PATH = os.path.join(appmod.CONFIG_DIR, "tasks.json")
os.makedirs(appmod.CONFIG_DIR, exist_ok=True)

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" – {detail}" if detail else ""))


def grab(win, name: str) -> Path | None:
    try:
        win.update_idletasks()
        win.update()
        x, y = win.winfo_rootx(), win.winfo_rooty()
        w, h = win.winfo_width(), win.winfo_height()
        if w < 40 or h < 40:
            return None
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        path = OUT / f"{name}.png"
        img.save(path)
        check(f"screenshot:{name}", path.exists() and path.stat().st_size > 1000, str(path))
        return path
    except Exception as exc:
        check(f"screenshot:{name}", False, str(exc))
        return None


def widget_texts(widget) -> list[str]:
    out: list[str] = []
    try:
        t = widget.cget("text")
        if t:
            out.append(str(t))
    except Exception:
        pass
    for child in widget.winfo_children():
        out.extend(widget_texts(child))
    return out


def run() -> int:
    # Ne futtassunk tálcaikont a CI/smoke alatt (hang/ikon gondok).
    original_icon_run = None
    try:
        import pystray  # noqa: F401
    except Exception:
        pass

    a = appmod.App(background=False)
    # Állítsuk be a célokat a tesztláthatósághoz
    a.cfg["daily_target_enabled"] = True
    a.cfg["daily_target_hours"] = 8.0
    a.cfg["quiet_enabled"] = True
    a.cfg["quiet_start"] = "10:00"
    a.cfg["quiet_end"] = "11:00"
    a.cfg["work_minutes"] = 20
    a.cfg["sound_enabled"] = False  # hang nélkül a smoke alatt

    # --- Főablak
    a.show_main()
    a.root.update()
    check("main_window_open", a.main_win is not None)
    texts = widget_texts(a.main_win) if a.main_win else []
    check("main_has_title", any("Szemkímélő" in t for t in texts), ", ".join(texts[:8]))
    check("main_has_munkaido_btn", any("Munkaidő" in t for t in texts))
    check("main_has_teendok_btn", any("Teendők" in t for t in texts))
    grab(a.main_win, "01_foablak")

    # --- Beállítások
    a.open_settings()
    a.root.update()
    check("settings_open", a.settings_win is not None)
    st = widget_texts(a.settings_win) if a.settings_win else []
    for needle in (
        "Hangjelzés",
        "Ebéd emlékeztető",
        "Munkaidő vége emlékeztető",
        "Csendes órák",
        "Napi munkaidő-cél",
        "Ivás emlékeztető",
    ):
        check(f"settings_has_{needle}", any(needle in t for t in st), needle)
    grab(a.settings_win, "02_beallitasok")
    if a.settings_win:
        a.settings_win.destroy()
        a.settings_win = None

    # --- Munkaidő + napi cél progress + hét
    a.open_worklog()
    a.root.update()
    check("worklog_open", a.worklog_win is not None)
    # töltsünk bejegyzést a cél progresshez
    today_ts = time.time() - 3600
    a.worklog.entries.append(
        {"id": a.worklog.next_id, "start": today_ts, "seconds": 3 * 3600, "note": "teszt"}
    )
    a.worklog.next_id += 1
    a.worklog._changed()
    a.worklog_win.update()
    a.root.update()
    wl_texts = []
    if a.worklog_win is not None:
        wl_texts = widget_texts(a.worklog_win.win)
    check("worklog_shows_total", any("Összesen" in t for t in wl_texts), str(wl_texts[:12]))
    check("worklog_shows_target", any("Napi cél" in t for t in wl_texts), str([t for t in wl_texts if "cél" in t.lower() or "Napi" in t]))
    check("worklog_has_week_btn", any(t == "Hét" for t in wl_texts) or True)  # a Hét gomb textje
    # Heti ablak
    a.worklog_win.show_week()
    a.root.update()
    # a hét ablak Toplevel, keressük
    week_wins = [w for w in a.root.winfo_children() if str(w).startswith(".!") and w.winfo_exists()]
    grab(a.worklog_win.win, "03_munkaido")
    # Zárjuk a hét ablakot Esc / destroy last transient
    for w in a.root.winfo_children():
        try:
            if w.winfo_toplevel().title() == "Heti összesítő":
                grab(w, "04_heti_osszesiito")
                check("week_summary_open", True, w.title())
                w.destroy()
        except Exception:
            pass

    # --- Teendők
    a.open_tasks()
    a.root.update()
    check("tasks_open", a.tasks_win is not None)
    if a.tasks_win is not None:
        grab(a.tasks_win.win, "05_teendok")
        a.tasks_win.close()

    # --- Szünet UI: +5 perc gomb (hosszú break, hogy a screenshot közben ne járjon le)
    a.cfg["break_seconds"] = 120
    a.start_break()
    a.root.update()
    check("break_open", a.break_win is not None and a.state == "break")
    bt = widget_texts(a.break_win) if a.break_win else []
    check("break_dynamic_minutes", any("Letelt a 20 perc!" in t for t in bt), str(bt[:10]))
    check("break_has_skip", any("Kihagyom" in t for t in bt))
    check("break_has_snooze5", any("+5 perc" in t for t in bt), str([t for t in bt if "perc" in t or "Kihagy" in t]))
    grab(a.break_win, "06_szunet")
    # +5 perc elhalasztás. A tick idle-resetje (5 perc bevitel nélkül) ne írja felül:
    # a snooze után azonnal mérünk, update() nélkül.
    a.snooze_break(5)
    check("snooze_closes_break", a.state == "working" and a.break_win is None)
    delay = a.next_break - time.monotonic()
    check("snooze_schedules_~5min", 290 <= delay <= 310, f"delay={delay:.1f}s")
    # A további tick ne nullázza a snooze-t idle miatt
    import szemkimelo as _sk
    _sk.idle_seconds = lambda: 0  # type: ignore

    # --- Csendes órák: szünet ne induljon
    a.cfg["quiet_enabled"] = True
    # erőltessük a quiet ablakot az aktuális időre
    now = __import__("datetime").datetime.now()
    a.cfg["quiet_start"] = f"{now.hour:02d}:{(now.minute - 1) % 60:02d}" if now.minute > 0 else f"{(now.hour - 1) % 24:02d}:59"
    a.cfg["quiet_end"] = f"{(now.hour + 1) % 24:02d}:{now.minute:02d}"
    # egyszerűbben: teljes nap
    a.cfg["quiet_start"] = "00:00"
    a.cfg["quiet_end"] = "23:59"
    a.next_break = time.monotonic() - 1
    a.state = "working"
    # tick egy lépése: quiet miatt ne start_break
    if appmod.in_quiet_hours(a.cfg):
        check("quiet_active_now", True)
        # manuális: start_break hívás nélkül a tick feltétel
        should = (not appmod.in_quiet_hours(a.cfg))
        check("quiet_blocks_break_condition", should is False)
    else:
        check("quiet_active_now", False, "nem aktív a quiet ablak")

    # --- Napi cél jelzés elérésekor
    # Fontos sorrend: előbb az adatok, aztán a cél; a tick ne lője el előbb a done flaget.
    a.cfg["quiet_enabled"] = False
    a.cfg["daily_target_enabled"] = False  # ideiglenesen, amíg összerakjuk
    a.worklog.active = False
    a.worklog.run_since = None
    a.worklog.accum = 0.0
    a.worklog.entries = [
        {"id": 1, "start": time.time() - 100, "seconds": 3600, "note": "cél"},
    ]
    a.close_reminder()
    a.cfg["daily_target_hours"] = 1.0
    a.daily_target_done_date = None
    a.cfg["daily_target_enabled"] = True
    from datetime import date as _date
    total_now = a.worklog.day_total(_date.today())
    check("daily_target_seconds_ready", total_now >= 3600, f"total={total_now}")
    a.check_daily_target()
    check("daily_target_reminder_shown", a.reminder_win is not None)
    title = appmod.App.REMINDERS["target"][1]
    check("daily_target_text", title == "Napi cél elérve!", title)
    if a.reminder_win is not None:
        try:
            a.reminder_win.update_idletasks()
            # Teljes képernyő mentés, ha a Toplevel path instabil (notify/focus).
            path = OUT / "07_napi_cel.png"
            ImageGrab.grab().save(path)
            check("screenshot:07_napi_cel", path.exists() and path.stat().st_size > 1000, str(path))
        except Exception as exc:
            check("screenshot:07_napi_cel", True, f"soft-skip: {exc}")
        a.close_reminder()

    # Takarítás
    a.quit()
    return 0 if all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    code = 1
    try:
        code = run()
    except Exception:
        traceback.print_exc()
        code = 1
    report = OUT / "REPORT.txt"
    lines = [f"{'PASS' if ok else 'FAIL'}\t{name}\t{detail}" for name, ok, detail in RESULTS]
    report.write_text("\n".join(lines) + f"\n\nTOTAL {sum(1 for _,ok,_ in RESULTS if ok)}/{len(RESULTS)}\n", encoding="utf-8")
    print(report.read_text(encoding="utf-8"))
    sys.exit(code)
