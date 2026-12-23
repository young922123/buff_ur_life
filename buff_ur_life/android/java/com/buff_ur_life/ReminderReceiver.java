package com.buff_ur_life;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;
import java.util.Locale;

/**
 * The daily reminder notification (Android).
 *
 * The app (notify.py) writes the settings and the text for the coming days into the
 * "buff_reminder" SharedPreferences and calls schedule(). An exact alarm then wakes this
 * receiver at the user's reminder time — even when the app is closed — and it posts the
 * notification and schedules the next day. After a reboot or an app update it schedules
 * again (alarms don't survive those). No Python is needed here, so it works without the
 * app running.
 */
public class ReminderReceiver extends BroadcastReceiver {
    public static final String PREFS = "buff_reminder";
    public static final String ACTION_REMIND = "com.buff_ur_life.REMIND";
    private static final String CHANNEL = "daily_reminder";
    private static final int NOTIFICATION_ID = 1;

    @Override
    public void onReceive(Context context, Intent intent) {
        if (ACTION_REMIND.equals(intent.getAction())) {
            show(context);
        }
        schedule(context);  // the next one (also after BOOT_COMPLETED / MY_PACKAGE_REPLACED)
    }

    private static PendingIntent alarmIntent(Context context) {
        Intent intent = new Intent(context, ReminderReceiver.class).setAction(ACTION_REMIND);
        return PendingIntent.getBroadcast(context, 1, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** Set (or, when reminders are off, cancel) the alarm for the next reminder time. */
    public static void schedule(Context context) {
        SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        AlarmManager alarms = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        PendingIntent pending = alarmIntent(context);
        alarms.cancel(pending);
        if (!prefs.getBoolean("enabled", false)) {
            return;
        }
        Calendar at = Calendar.getInstance();
        at.set(Calendar.HOUR_OF_DAY, prefs.getInt("hour", 21));
        at.set(Calendar.MINUTE, prefs.getInt("minute", 0));
        at.set(Calendar.SECOND, 0);
        at.set(Calendar.MILLISECOND, 0);
        if (at.getTimeInMillis() <= System.currentTimeMillis() + 1000) {
            at.add(Calendar.DAY_OF_YEAR, 1);  // today's time has passed: tomorrow
        }
        long when = at.getTimeInMillis();
        if (Build.VERSION.SDK_INT >= 31 && !alarms.canScheduleExactAlarms()) {
            // exact alarms not allowed for this app: Android may deliver it a few minutes late
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, when, pending);
        } else {
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, when, pending);
        }
    }

    /** Post today's reminder now (also used by the settings page's test button). */
    public static void show(Context context) {
        SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String today = new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(new Date());
        String title = prefs.getString("title", "輕日常");
        String body = prefs.getString("body_" + today,
                prefs.getString("body_default", "打開輕日常看看今天的任務吧"));
        WidgetData widgets = new WidgetData(context);
        if (widgets.hasToggles()) {  // tasks were checked off on the widget since then
            body = widgets.reminderBody();
        }

        NotificationManager manager =
                (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        Notification.Builder builder;
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL, "每日提醒", NotificationManager.IMPORTANCE_DEFAULT);
            channel.setDescription("每天在設定的時間提醒你今天的任務");
            manager.createNotificationChannel(channel);
            builder = new Notification.Builder(context, CHANNEL);
        } else {
            builder = new Notification.Builder(context);
        }
        // tapping the notification opens the app
        Intent open = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
        PendingIntent tap = open == null ? null : PendingIntent.getActivity(
                context, 0, open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        String first = body.split("\n", 2)[0];
        builder.setSmallIcon(context.getApplicationInfo().icon)
                .setContentTitle(title)
                .setContentText(first)
                .setStyle(new Notification.BigTextStyle().bigText(body))
                .setAutoCancel(true);
        if (tap != null) {
            builder.setContentIntent(tap);
        }
        manager.notify(NOTIFICATION_ID, builder.build());
    }
}
