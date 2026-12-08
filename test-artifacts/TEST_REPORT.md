# Szemkímélő – komplett tesztriport

**Dátum:** 2026-12-08  
**Verziók:** Windows forrás (v1.5.0 funkciók), Android APK `android-v1.4.0`  
**Környezet:** Windows 11, Python 3.13, Android emulátor AVD `szk`

## Összefoglaló

| Réteg | Eredmény |
|---|---|
| Unit / integráció (`python -m unittest`) | **40/40 PASS** |
| Windows vizuális smoke (`tests/visual_windows_smoke.py`) | **33/33 PASS** |
| Android vizuális smoke (`tests/visual_android_smoke.py`) | **25/25 PASS** |

Nincs internet/hálózati függőség a funkciókban; a tesztek is helyi adatot használnak.

## Mit fed le a unit réteg (`tests/test_*.py`)

- Munkaidő stopper: start/pause/split/stop, CSV export/import, crash recovery  
- Teendők: hozzáadás, kipipálás, átrendezés, átmenő nyitottak, CSV  
- **Új:** csendes órák (nappali + éjféli átnyúlás), heti összesítő, napi cél számítás, config merge

## Windows vizuális ellenőrzés

Képek: `test-artifacts/visual-windows/`

| Kép | Mit igazol |
|---|---|
| `01_foablak.png` | Főablak, Munkaidő / Teendők gombok |
| `02_beallitasok.png` | Hangjelzés, ebéd, munkaidő vége, **csendes órák**, **napi cél**, ivás |
| `03_munkaido.png` | Napi összesítő + **Napi cél progress** (pl. 37%) + **Hét** gomb |
| `05_teendok.png` | Teendők ablak |
| `06_szunet.png` | „Letelt a 20 perc!” + **Kihagyom** + **+5 perc** |
| `07_napi_cel.png` | „Napi cél elérve!” emlékeztető |

Funkcionális assert-ek: snooze ≈ 300 mp, quiet blokkolja a szünetet, napi cél jelzés szövege.

## Android vizuális ellenőrzés

Képek: `test-artifacts/visual-android/`

| Kép | Mit igazol |
|---|---|
| `01/02_fooldal*.png` | Főképernyő, Szünet szekció |
| `03_scroll_settings.png` | **Munkaidő vége**, **Csendes órák**, **Napi cél** |
| `04_inditas_utan.png` / futó állapot | Indítás után Leállítás / Szünet most |
| `05_szunet.png` | Overlay + értesítés: „Letelt a 20 perc!” és **+5 perc** |
| `06_after_snooze.png` | +5 perc / BREAK_SNOOZE után |
| `07_munkaido.png` | Munkaidő fül, napi összesítő |
| `08_heti.png` | **Heti összesítő** dialógus |
| (dumpsys) | `StatusWidgetProvider` regisztrálva |

## Futtatás

```powershell
# Unit
python -m unittest discover -s tests -v

# Windows vizuális (izolált temp config)
python tests/visual_windows_smoke.py

# Android (futó emulátor + adb a PATH-on)
python tests/visual_android_smoke.py
```

## Megjegyzések

- Az Android szünet overlay UIAutomatorral gyakran nem látszik (SYSTEM_ALERT_WINDOW); a smoke ezért screencap + notification dumpsys alapján is igazol.  
- Windows smoke alatt a hangjelzés ki van kapcsolva.  
- A valódi felhasználói `%APPDATA%\Szemkimelo` configot a Windows smoke nem módosítja.
