package com.buff_ur_life;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;

import com.buff_ur_life.buff_ur_life.R;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/**
 * What the home-screen widgets show. The app (android_widgets.py) writes "data": the
 * tasks and events of the coming days and the theme's colours. A tap on a task is kept in
 * "toggles" (task id -> done) until the app next opens and takes it over, so checking
 * tasks off works without the app (and Python) running.
 */
public class WidgetData {
    public static final String PREFS = "buff_widgets";
    private final JSONObject data;
    private final JSONObject toggles;

    public WidgetData(Context context) {
        SharedPreferences prefs = prefs(context);
        data = parse(prefs.getString("data", "{}"));
        toggles = parse(prefs.getString("toggles", "{}"));
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    private static JSONObject parse(String json) {
        try {
            return new JSONObject(json);
        } catch (JSONException e) {
            return new JSONObject();
        }
    }

    public static String dayKey(int daysFromNow) {
        Calendar day = Calendar.getInstance();
        day.add(Calendar.DAY_OF_YEAR, daysFromNow);
        return new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(day.getTime());
    }

    public int color(String name, String fallback) {
        try {
            return Color.parseColor(data.getJSONObject("colors").getString(name));
        } catch (JSONException | IllegalArgumentException e) {
            return Color.parseColor(fallback);
        }
    }

    /** "tasks" or "events" of one day, already in time order. */
    public List<JSONObject> items(String kind, String day) {
        List<JSONObject> found = new ArrayList<>();
        JSONArray all = data.optJSONArray(kind);
        for (int i = 0; all != null && i < all.length(); i++) {
            JSONObject item = all.optJSONObject(i);
            if (item != null && day.equals(item.optString("day"))) {
                found.add(item);
            }
        }
        return found;
    }

    public boolean done(JSONObject task) {
        return toggles.optBoolean(task.optString("id"), task.optBoolean("done"));
    }

    public boolean hasToggles() {
        return toggles.length() > 0;
    }

    /** A tap on a task: check it off / un-check it. */
    public static void toggle(Context context, String id) {
        WidgetData now = new WidgetData(context);
        JSONArray tasks = now.data.optJSONArray("tasks");
        for (int i = 0; tasks != null && i < tasks.length(); i++) {
            JSONObject task = tasks.optJSONObject(i);
            if (task != null && id.equals(task.optString("id"))) {
                try {
                    now.toggles.put(id, !now.done(task));
                } catch (JSONException e) {
                    return;
                }
                prefs(context).edit().putString("toggles", now.toggles.toString()).commit();
                return;
            }
        }
    }

    /** Today's reminder text with the widget's check-offs taken into account. */
    public String reminderBody() {
        List<String> lines = new ArrayList<>();
        for (JSONObject event : items("events", dayKey(0))) {
            lines.add(line(event));
        }
        for (JSONObject task : items("tasks", dayKey(0))) {
            if (!done(task)) {
                lines.add(line(task));
            }
        }
        if (lines.isEmpty()) {
            return "今天的事都做完了，好好休息！";
        }
        Collections.sort(lines);  // "• 09:00 ..." sorts by time; untimed ones after
        StringBuilder body = new StringBuilder("今天有 " + lines.size() + " 件事：");
        for (String line : lines) {
            body.append("\n").append(line);
        }
        return body.toString();
    }

    private static String line(JSONObject item) {
        String time = item.optString("time");
        return "• " + (time.isEmpty() ? "" : time + " ") + item.optString("title");
    }

    /** Redraw every placed widget (called by the app, after a tap, and at midnight). */
    public static void refresh(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        for (Class<?> widget : new Class<?>[]{TaskWidget.class, ScheduleWidget.class}) {
            int[] ids = manager.getAppWidgetIds(new ComponentName(context, widget));
            if (ids.length > 0) {
                context.sendBroadcast(new Intent(context, widget)
                        .setAction(AppWidgetManager.ACTION_APPWIDGET_UPDATE)
                        .putExtra(AppWidgetManager.EXTRA_APPWIDGET_IDS, ids));
                manager.notifyAppWidgetViewDataChanged(ids, R.id.widget_list);
            }
        }
    }

    /** Have `widget` redrawn just after midnight, when "today" changes. */
    static void refreshAtMidnight(Context context, Class<?> widget) {
        Calendar midnight = Calendar.getInstance();
        midnight.add(Calendar.DAY_OF_YEAR, 1);
        midnight.set(Calendar.HOUR_OF_DAY, 0);
        midnight.set(Calendar.MINUTE, 0);
        midnight.set(Calendar.SECOND, 5);
        PendingIntent pending = PendingIntent.getBroadcast(context, 0,
                new Intent(context, widget).setAction(BaseWidget.ACTION_NEW_DAY),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        ((AlarmManager) context.getSystemService(Context.ALARM_SERVICE))
                .setAndAllowWhileIdle(AlarmManager.RTC, midnight.getTimeInMillis(), pending);
    }
}
