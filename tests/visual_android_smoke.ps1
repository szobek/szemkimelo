# Android vizuális + funkcionális smoke (emulátor + adb).
$ErrorActionPreference = "Continue"
$sdk = "$env:LOCALAPPDATA\Android\Sdk"
$env:Path = "$sdk\platform-tools;$sdk\emulator;$env:Path"
$OUT = "f:\projects\windows\202020\test-artifacts\visual-android"
New-Item -ItemType Directory -Force -Path $OUT | Out-Null
$pkg = "hu.szobek.szemkimelo"
$results = New-Object System.Collections.Generic.List[string]

function Ok([string]$name, [bool]$pass, [string]$detail="") {
  $mark = if ($pass) { "PASS" } else { "FAIL" }
  $line = "[$mark] $name"
  if ($detail) { $line += " – $detail" }
  Write-Output $line
  $results.Add("$mark`t$name`t$detail")
}

function Shot([string]$name) {
  $remote = "/sdcard/$name.png"
  $local = Join-Path $OUT "$name.png"
  adb shell screencap -p $remote | Out-Null
  adb pull $remote $local 2>$null | Out-Null
  adb shell rm $remote 2>$null | Out-Null
  $ok = (Test-Path $local) -and ((Get-Item $local).Length -gt 2000)
  Ok "screenshot:$name" $ok $local
}

function Get-UiXml {
  adb shell uiautomator dump /sdcard/ui.xml 2>$null | Out-Null
  return (adb shell cat /sdcard/ui.xml 2>$null | Out-String)
}

function Find-Bounds([string]$xml, [string]$text) {
  $escaped = [regex]::Escape($text)
  $m = [regex]::Match($xml, "text=`"$escaped`"[^>]*bounds=`"\[(\d+),(\d+)\]\[(\d+),(\d+)\]"")
  if (-not $m.Success) {
    $m = [regex]::Match($xml, "bounds=`"\[(\d+),(\d+)\]\[(\d+),(\d+)\]`"[^>]*text=`"$escaped`"")
  }
  if (-not $m.Success) { return $null }
  $x = [int](([int]$m.Groups[1].Value + [int]$m.Groups[3].Value) / 2)
  $y = [int](([int]$m.Groups[2].Value + [int]$m.Groups[4].Value) / 2)
  return @{ X = $x; Y = $y }
}

function Tap-Text([string]$text) {
  $xml = Get-UiXml
  $b = Find-Bounds $xml $text
  if ($null -eq $b) { return $false }
  adb shell input tap $b.X $b.Y
  Start-Sleep -Milliseconds 800
  return $true
}

function Has-Text([string]$text) {
  $xml = Get-UiXml
  return $xml.Contains($text)
}

function Ensure-Device {
  $devs = adb devices | Out-String
  if ($devs -match "emulator-\d+\s+device") { return $true }
  Write-Output "Emulator not online – starting szk..."
  Start-Process -FilePath "$sdk\emulator\emulator.exe" -ArgumentList @("-avd","szk","-no-snapshot-save") -WindowStyle Normal
  $deadline = (Get-Date).AddMinutes(3)
  do {
    Start-Sleep -Seconds 4
    $devs = adb devices | Out-String
    if ($devs -match "emulator-\d+\s+device") {
      $boot = (adb shell getprop sys.boot_completed 2>$null | Out-String).Trim()
      if ($boot -eq "1") { return $true }
    }
  } while ((Get-Date) -lt $deadline)
  return $false
}

if (-not (Ensure-Device)) {
  Ok "emulator_ready" $false "timeout"
  $results | Set-Content (Join-Path $OUT "REPORT.txt") -Encoding UTF8
  exit 1
}
Ok "emulator_ready" $true

adb install -r "f:\projects\windows\202020\test-artifacts\Szemkimelo-android.apk" 2>&1 | Out-Null
adb shell am force-stop $pkg
Start-Sleep -Milliseconds 500
adb shell am start -n "$pkg/.MainActivity" | Out-Null
Start-Sleep -Seconds 2
Ok "app_launched" ([bool](adb shell pidof $pkg))
Shot "01_fooldal"

# Engedély dialógus
if (Has-Text "Engedély") {
  if (-not (Tap-Text "Indítás így")) { Tap-Text "Bezárás" | Out-Null }
  Start-Sleep -Seconds 1
}

Ok "main_has_title" (Has-Text "Szemkímélő")
Ok "main_has_szunet" (Has-Text "Szünet")
Shot "02_fooldal_clean"

# Scroll down for new settings
adb shell input swipe 540 1700 540 500 350
Start-Sleep -Milliseconds 700
Shot "03_scroll_settings"
Ok "has_munkaido_vege" (Has-Text "Munkaidő vége")
Ok "has_csendes" ((Has-Text "Csendes órák") -or (Has-Text "Ne zavarj"))
Ok "has_napi_cel" ((Has-Text "Napi cél") -or (Has-Text "Napi munkaidő"))

# Back to top + start
adb shell input swipe 540 500 540 1700 350
Start-Sleep -Milliseconds 600
if (Has-Text "Indítás") {
  Ok "tap_inditas" (Tap-Text "Indítás")
  Start-Sleep -Seconds 1
  if (Has-Text "Engedély") { Tap-Text "Indítás így" | Out-Null; Start-Sleep -Seconds 1 }
  Shot "04_inditas_utan"
  Ok "running_ui" ((Has-Text "Leállítás") -or (Has-Text "Szünet most"))
} else {
  Ok "tap_inditas" $false "Indítás not found (maybe already running)"
  Ok "running_ui" ((Has-Text "Leállítás") -or (Has-Text "Szünet most"))
}

if (Has-Text "Szünet most") {
  Ok "tap_break_now" (Tap-Text "Szünet most")
  Start-Sleep -Seconds 2
  Shot "05_szunet"
  Ok "break_visible" ((Has-Text "Letelt") -or (Has-Text "Kihagyom") -or (Has-Text "pislogj"))
  $snooze = (Has-Text "+5 perc")
  Ok "break_has_plus5" $snooze
  if ($snooze) {
    Ok "tap_plus5" (Tap-Text "+5 perc")
    Start-Sleep -Seconds 1
    Shot "06_after_snooze"
  } elseif (Has-Text "Kihagyom") {
    Tap-Text "Kihagyom" | Out-Null
  }
} else {
  Ok "tap_break_now" $false
  Ok "break_visible" $false
  Ok "break_has_plus5" $false
}

# Munkaidő tab
adb shell am start -n "$pkg/.MainActivity" | Out-Null
Start-Sleep -Seconds 1
$tab = Tap-Text "⏱ Munkaidő"
if (-not $tab) { $tab = Tap-Text "Munkaidő" }
Ok "open_worklog_tab" $tab
Start-Sleep -Milliseconds 800
Shot "07_munkaido"
Ok "worklog_content" ((Has-Text "Napi összesítő") -or (Has-Text "Összesen") -or (Has-Text "Indítás"))
Ok "worklog_week_btn" (Has-Text "Heti összesítő")
if (Has-Text "Heti összesítő") {
  Ok "open_week" (Tap-Text "Heti összesítő")
  Start-Sleep -Milliseconds 800
  Shot "08_heti"
  if (Has-Text "Bezárás") { Tap-Text "Bezárás" | Out-Null }
}

$widgets = adb shell dumpsys appwidget 2>$null | Out-String
Ok "widget_provider_registered" ($widgets -match "StatusWidgetProvider")

$pass = @($results | Where-Object { $_.StartsWith("PASS") }).Count
$total = $results.Count
$report = Join-Path $OUT "REPORT.txt"
(@($results) + @("", "TOTAL $pass/$total")) | Set-Content $report -Encoding UTF8
Write-Output ""
Write-Output "TOTAL $pass/$total"
Write-Output "Report: $report"
if ($pass -lt $total) { exit 1 } else { exit 0 }
