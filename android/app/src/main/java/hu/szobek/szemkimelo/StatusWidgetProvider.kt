package hu.szobek.szemkimelo

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.text.format.DateFormat
import android.widget.RemoteViews
import java.util.Date

/** Kezdőképernyő-widget: következő szünet + munkaidő-stopper állapot (helyi adat, nincs hálózat). */
class StatusWidgetProvider : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        ids.forEach { update(context, manager, it) }
    }

    companion object {
        fun updateAll(context: Context) {
            val mgr = AppWidgetManager.getInstance(context)
            val ids = mgr.getAppWidgetIds(ComponentName(context, StatusWidgetProvider::class.java))
            if (ids.isEmpty()) return
            ids.forEach { update(context, mgr, it) }
        }

        private fun update(context: Context, manager: AppWidgetManager, id: Int) {
            val prefs = Prefs(context)
            val log = WorkLog(context)
            val views = RemoteViews(context.packageName, R.layout.status_widget)

            val breakText = when {
                !prefs.running -> "Emlékeztető: leállítva"
                prefs.nextBreakAt <= 0L -> "Szünet folyamatban…"
                else -> {
                    val t = DateFormat.getTimeFormat(context).format(Date(prefs.nextBreakAt))
                    "Következő szünet: $t"
                }
            }
            views.setTextViewText(R.id.widget_break, breakText)

            val elapsed = log.elapsedMs()
            val workText = when (log.state) {
                WorkState.IDLE -> "Munkaidő: nincs mérés"
                WorkState.RUNNING -> "Munkaidő: fut · ${fmtHms(elapsed)}"
                WorkState.PAUSED -> "Munkaidő: szünet · ${fmtHms(elapsed)}"
            }
            views.setTextViewText(R.id.widget_work, workText)

            val open = PendingIntent.getActivity(
                context, 0, Intent(context, MainActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            )
            views.setOnClickPendingIntent(R.id.widget_root, open)
            manager.updateAppWidget(id, views)
        }
    }
}
