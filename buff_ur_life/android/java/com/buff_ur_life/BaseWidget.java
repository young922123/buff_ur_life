package com.buff_ur_life;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.widget.RemoteViews;

import com.buff_ur_life.buff_ur_life.R;

/** What both widgets share: a rounded card with a header (opens the app) and a list. */
abstract class BaseWidget extends AppWidgetProvider {
    static final String ACTION_NEW_DAY = "com.buff_ur_life.WIDGET_NEW_DAY";

    abstract String kind();

    abstract String title(WidgetData data);

    abstract String emptyText();

    abstract int icon();

    /** What a tap on a list row does (the row fills in the details). */
    abstract PendingIntent rowTap(Context context);

    @Override
    public void onReceive(Context context, Intent intent) {
        if (ACTION_NEW_DAY.equals(intent.getAction())) {
            WidgetData.refresh(context);
        } else {
            super.onReceive(context, intent);
        }
    }

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] ids) {
        WidgetData data = new WidgetData(context);
        for (int id : ids) {
            RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.widget);
            views.setInt(R.id.widget_background, "setColorFilter", data.color("bg", "#FFFCF5"));
            views.setImageViewResource(R.id.widget_icon, icon());
            views.setTextViewText(R.id.widget_title, title(data));
            views.setTextColor(R.id.widget_title, data.color("title", "#111111"));
            views.setTextViewText(R.id.widget_empty, emptyText());
            views.setTextColor(R.id.widget_empty, data.color("sub", "#8A8178"));
            views.setOnClickPendingIntent(R.id.widget_header, openApp(context, 0));

            Intent rows = new Intent(context, WidgetListService.class).putExtra("kind", kind());
            // (extras alone don't tell two lists apart: Android compares the data)
            rows.setData(Uri.parse("buff-widget://" + kind() + "/" + id));
            views.setRemoteAdapter(R.id.widget_list, rows);
            views.setEmptyView(R.id.widget_list, R.id.widget_empty);
            views.setPendingIntentTemplate(R.id.widget_list, rowTap(context));
            manager.updateAppWidget(id, views);
        }
        manager.notifyAppWidgetViewDataChanged(ids, R.id.widget_list);
        WidgetData.refreshAtMidnight(context, getClass());
    }

    static PendingIntent openApp(Context context, int flags) {
        Intent open = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
        return PendingIntent.getActivity(context, 10, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE | flags);
    }
}
