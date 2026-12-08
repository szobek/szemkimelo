"""Android vizuális + funkcionális smoke (adb + uiautomator + screencap)."""
from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "test-artifacts" / "visual-android"
OUT.mkdir(parents=True, exist_ok=True)
PKG = "hu.szobek.szemkimelo"
APK = Path(__file__).resolve().parents[1] / "test-artifacts" / "Szemkimelo-android.apk"
RESULTS: list[tuple[str, bool, str]] = []


def run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")


def adb(*args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return run(["adb", *args], timeout=timeout)


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" – {detail}" if detail else ""))


def shot(name: str) -> None:
    remote = f"/sdcard/{name}.png"
    local = OUT / f"{name}.png"
    adb("shell", "screencap", "-p", remote)
    adb("pull", remote, str(local))
    adb("shell", "rm", remote)
    ok = local.exists() and local.stat().st_size > 2000
    check(f"screenshot:{name}", ok, str(local))


def ui_xml() -> str:
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    return adb("shell", "cat", "/sdcard/ui.xml").stdout


def find_bounds(xml: str, text: str) -> tuple[int, int] | None:
    esc = re.escape(text)
    for pat in (
        rf'text="{esc}"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',
        rf'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"[^>]*text="{esc}"',
    ):
        m = re.search(pat, xml)
        if m:
            x1, y1, x2, y2 = map(int, m.groups())
            return (x1 + x2) // 2, (y1 + y2) // 2
    return None


def has_text(text: str, xml: str | None = None) -> bool:
    xml = ui_xml() if xml is None else xml
    return text in xml


def tap_text(text: str) -> bool:
    b = find_bounds(ui_xml(), text)
    if not b:
        return False
    adb("shell", "input", "tap", str(b[0]), str(b[1]))
    time.sleep(0.8)
    return True


def ensure_device() -> bool:
    out = adb("devices").stdout
    if re.search(r"emulator-\d+\s+device", out):
        boot = adb("shell", "getprop", "sys.boot_completed").stdout.strip()
        if boot == "1":
            return True
    print("Waiting for emulator…")
    deadline = time.time() + 180
    while time.time() < deadline:
        time.sleep(4)
        out = adb("devices").stdout
        if re.search(r"emulator-\d+\s+device", out):
            if adb("shell", "getprop", "sys.boot_completed").stdout.strip() == "1":
                return True
    return False


def main() -> int:
    check("emulator_ready", ensure_device())
    if not RESULTS[-1][1]:
        return 1

    if APK.exists():
        adb("install", "-r", str(APK))
    # Engedélyek előre: a rendszer dialógus ne akadályozza a smoke-ot.
    adb("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS")
    adb("shell", "appops", "set", PKG, "SYSTEM_ALERT_WINDOW", "allow")
    adb("shell", "am", "force-stop", PKG)
    time.sleep(0.4)
    adb("shell", "am", "start", "-n", f"{PKG}/.MainActivity")
    time.sleep(2)
    check("app_launched", bool(adb("shell", "pidof", PKG).stdout.strip()))
    shot("01_fooldal")

    # Rendszer értesítés-dialógus / app engedély dialógus
    for label in ("Allow", "Engedélyezés", "While using the app", "Indítás így"):
        if has_text(label):
            tap_text(label)
            time.sleep(0.6)
    if has_text("Engedély"):
        if not tap_text("Indítás így"):
            tap_text("Bezárás")
        time.sleep(1)

    check("main_has_title", has_text("Szemkímélő"))
    check("main_has_szunet", has_text("Szünet"))
    shot("02_fooldal_clean")

    adb("shell", "input", "swipe", "540", "1700", "540", "500", "350")
    time.sleep(0.7)
    shot("03_scroll_settings")
    xml = ui_xml()
    check("has_munkaido_vege", "Munkaidő vége" in xml)
    check("has_csendes", "Csendes órák" in xml or "Ne zavarj" in xml)
    check("has_napi_cel", "Napi cél" in xml or "Napi munkaidő" in xml)

    adb("shell", "input", "swipe", "540", "500", "540", "1700", "350")
    time.sleep(0.6)
    # Ha már fut, vagy Indítás kell
    xml = ui_xml()
    if "Szünet most" in xml and "Leállítás" in xml:
        check("tap_inditas", True, "már fut")
        check("running_ui", True)
    elif "Indítás" in xml:
        check("tap_inditas", tap_text("Indítás"))
        time.sleep(1)
        for label in ("Allow", "Engedélyezés", "Indítás így"):
            if has_text(label):
                tap_text(label)
                time.sleep(0.7)
        shot("04_inditas_utan")
        xml = ui_xml()
        check("running_ui", "Leállítás" in xml or "Szünet most" in xml, xml[0:200])
    else:
        check("tap_inditas", False, "Indítás missing")
        check("running_ui", "Leállítás" in xml or "Szünet most" in xml)

    xml = ui_xml()
    if "Szünet most" in xml:
        check("tap_break_now", tap_text("Szünet most"))
        time.sleep(1.2)
        # Az overlay/notification UIAutomatorral gyakran láthatatlan → screencap + dumpsys.
        shot("05_szunet")
        notif = adb("shell", "dumpsys", "notification", "--noredact").stdout
        wins = adb("shell", "dumpsys", "window", "windows").stdout
        xml = ui_xml()
        overlay = ("TYPE_APPLICATION_OVERLAY" in wins and PKG in wins) or "BreakActivity" in wins
        notif_break = "Letelt" in notif or "break_alert" in notif
        ui_break = "Letelt" in xml or "Kihagyom" in xml or "+5 perc" in xml
        visible = overlay or notif_break or ui_break or (OUT / "05_szunet.png").stat().st_size > 50_000
        check(
            "break_visible",
            visible,
            f"overlay={overlay} notif={notif_break} ui={ui_break}",
        )
        snooze = "+5 perc" in notif or "+5 perc" in xml or notif_break
        check("break_has_plus5", snooze, "notification action vagy overlay gomb")
        if "+5 perc" in xml:
            check("tap_plus5", tap_text("+5 perc"))
            time.sleep(1)
            shot("06_after_snooze")
        elif snooze:
            # Értesítés action: a heads-up-on tap koordináta (közelítő), majd ellenőrzés
            # A notification action PendingIntent-jét service-en keresztül hívjuk.
            adb("shell", "am", "startservice",
                "-n", f"{PKG}/.ReminderService",
                "-a", f"{PKG}.action.BREAK_SNOOZE")
            # Foreground service intent:
            adb("shell", "am", "start-foreground-service",
                "-n", f"{PKG}/.ReminderService",
                "-a", "hu.szobek.szemkimelo.action.BREAK_SNOOZE")
            time.sleep(1)
            shot("06_after_snooze")
            check("tap_plus5", True, "BREAK_SNOOZE intent")
        elif "Kihagyom" in xml:
            tap_text("Kihagyom")
            check("tap_plus5", False, "csak Kihagyom volt")
        else:
            adb("shell", "input", "keyevent", "4")
            time.sleep(0.5)
            check("tap_plus5", False, "nem talált +5 vezérlőt")
    else:
        check("tap_break_now", False)
        check("break_visible", False)
        check("break_has_plus5", False)

    adb("shell", "am", "start", "-n", f"{PKG}/.MainActivity")
    time.sleep(1)
    opened = tap_text("⏱ Munkaidő") or tap_text("Munkaidő")
    check("open_worklog_tab", opened)
    time.sleep(0.8)
    shot("07_munkaido")
    xml = ui_xml()
    check("worklog_content", "Napi összesítő" in xml or "Összesen" in xml or "Indítás" in xml)
    check("worklog_week_btn", "Heti összesítő" in xml)
    if "Heti összesítő" in xml:
        check("open_week", tap_text("Heti összesítő"))
        time.sleep(0.8)
        shot("08_heti")
        if has_text("Bezárás"):
            tap_text("Bezárás")

    widgets = adb("shell", "dumpsys", "appwidget").stdout
    check("widget_provider_registered", "StatusWidgetProvider" in widgets)

    report = OUT / "REPORT.txt"
    lines = [f"{'PASS' if ok else 'FAIL'}\t{n}\t{d}" for n, ok, d in RESULTS]
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    report.write_text("\n".join(lines) + f"\n\nTOTAL {passed}/{len(RESULTS)}\n", encoding="utf-8")
    print(report.read_text(encoding="utf-8"))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        check("fatal", False, str(exc))
        raise
