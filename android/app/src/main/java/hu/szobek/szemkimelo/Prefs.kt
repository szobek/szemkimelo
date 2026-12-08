package hu.szobek.szemkimelo

import android.content.Context
import java.util.Calendar

/** Az app beállításai és az időzítő állapota (SharedPreferences). */
class Prefs(context: Context) {
    private val sp = context.applicationContext
        .getSharedPreferences("szemkimelo", Context.MODE_PRIVATE)

    private fun int(key: String, def: Int) = sp.getInt(key, def)
    private fun bool(key: String, def: Boolean) = sp.getBoolean(key, def)
    private fun long(key: String, def: Long) = sp.getLong(key, def)
    private fun float(key: String, def: Float) = sp.getFloat(key, def)

    /** Be van-e kapcsolva az emlékeztető (fut-e a háttérszolgáltatás). */
    var running: Boolean
        get() = bool("running", false)
        set(v) = sp.edit().putBoolean("running", v).apply()

    var workMinutes: Int
        get() = int("work_minutes", 20)
        set(v) = sp.edit().putInt("work_minutes", v).apply()

    var breakSeconds: Int
        get() = int("break_seconds", 20)
        set(v) = sp.edit().putInt("break_seconds", v).apply()

    var lunchEnabled: Boolean
        get() = bool("lunch_enabled", true)
        set(v) = sp.edit().putBoolean("lunch_enabled", v).apply()

    var lunchHour: Int
        get() = int("lunch_hour", 12)
        set(v) = sp.edit().putInt("lunch_hour", v).apply()

    var lunchMinute: Int
        get() = int("lunch_minute", 0)
        set(v) = sp.edit().putInt("lunch_minute", v).apply()

    var workdayEndEnabled: Boolean
        get() = bool("workday_end_enabled", true)
        set(v) = sp.edit().putBoolean("workday_end_enabled", v).apply()

    var workdayEndHour: Int
        get() = int("workday_end_hour", 17)
        set(v) = sp.edit().putInt("workday_end_hour", v).apply()

    var workdayEndMinute: Int
        get() = int("workday_end_minute", 0)
        set(v) = sp.edit().putInt("workday_end_minute", v).apply()

    var waterEnabled: Boolean
        get() = bool("water_enabled", true)
        set(v) = sp.edit().putBoolean("water_enabled", v).apply()

    var waterMinutes: Int
        get() = int("water_minutes", 60)
        set(v) = sp.edit().putInt("water_minutes", v).apply()

    var quietEnabled: Boolean
        get() = bool("quiet_enabled", false)
        set(v) = sp.edit().putBoolean("quiet_enabled", v).apply()

    var quietStartHour: Int
        get() = int("quiet_start_hour", 10)
        set(v) = sp.edit().putInt("quiet_start_hour", v).apply()

    var quietStartMinute: Int
        get() = int("quiet_start_minute", 0)
        set(v) = sp.edit().putInt("quiet_start_minute", v).apply()

    var quietEndHour: Int
        get() = int("quiet_end_hour", 11)
        set(v) = sp.edit().putInt("quiet_end_hour", v).apply()

    var quietEndMinute: Int
        get() = int("quiet_end_minute", 0)
        set(v) = sp.edit().putInt("quiet_end_minute", v).apply()

    var dailyTargetEnabled: Boolean
        get() = bool("daily_target_enabled", true)
        set(v) = sp.edit().putBoolean("daily_target_enabled", v).apply()

    var dailyTargetHours: Float
        get() = float("daily_target_hours", 8f)
        set(v) = sp.edit().putFloat("daily_target_hours", v).apply()

    /** A napi cél jelzés utolsó napja (yyyyMMdd), 0 = még nem volt. */
    var dailyTargetDoneDay: Int
        get() = int("daily_target_done_day", 0)
        set(v) = sp.edit().putInt("daily_target_done_day", v).apply()

    var sound: Boolean
        get() = bool("sound", true)
        set(v) = sp.edit().putBoolean("sound", v).apply()

    var vibrate: Boolean
        get() = bool("vibrate", true)
        set(v) = sp.edit().putBoolean("vibrate", v).apply()

    /** True, ha most a csendes órák ablakában vagyunk (éjfélen átnyúló tartományt is kezel). */
    fun inQuietHours(nowMs: Long = System.currentTimeMillis()): Boolean {
        if (!quietEnabled) return false
        val cal = Calendar.getInstance().apply { timeInMillis = nowMs }
        val cur = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
        val start = quietStartHour * 60 + quietStartMinute
        val end = quietEndHour * 60 + quietEndMinute
        if (start == end) return false
        return if (start < end) cur in start until end else cur >= start || cur < end
    }

    /** Diagnosztika: az utolsó szünet tervezett és tényleges indulása (ms), valamint a megjelenítés módja. */
    var lastBreakPlanned: Long
        get() = long("last_break_planned", 0L)
        set(v) = sp.edit().putLong("last_break_planned", v).apply()

    var lastBreakFired: Long
        get() = long("last_break_fired", 0L)
        set(v) = sp.edit().putLong("last_break_fired", v).apply()

    var lastBreakMode: String
        get() = sp.getString("last_break_mode", "") ?: ""
        set(v) = sp.edit().putString("last_break_mode", v).apply()

    /** A következő szünet időpontja (ms, óra szerint); 0 = éppen szünet van / nincs tervezve. */
    var nextBreakAt: Long
        get() = long("next_break_at", 0L)
        set(v) = sp.edit().putLong("next_break_at", v).apply()
}
