package com.buff_ur_life;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

import com.buff_ur_life.buff_ur_life.R;

import org.json.JSONObject;

import java.util.List;

/** 今日任務: today's tasks; tap one to check it off (or un-check it). */
public class TaskWidget extends BaseWidget {
    static final String ACTION_TOGGLE = "com.buff_ur_life.WIDGET_TOGGLE";

    @Override
    public void onReceive(Context context, Intent intent) {
        String id = intent.getStringExtra("id");
        if (ACTION_TOGGLE.equals(intent.getAction()) && id != null) {
            WidgetData.toggle(context, id);
            WidgetData.refresh(context);
        } else {
            super.onReceive(context, intent);
        }
    }

    @Override
    String kind() {
        return "tasks";
    }

    @Override
    String title(WidgetData data) {
        List<JSONObject> tasks = data.items("tasks", WidgetData.dayKey(0));
        int done = 0;
        for (JSONObject task : tasks) {
            done += data.done(task) ? 1 : 0;
        }
        return tasks.isEmpty() ? "今日任務" : "今日任務  " + done + "/" + tasks.size();
    }

    @Override
    String emptyText() {
        return "今天沒有任務，好好休息";
    }

    @Override
    int icon() {
        return R.drawable.widget_cat;
    }

    @Override
    PendingIntent rowTap(Context context) {
        // mutable: the tapped row adds its task id (the target is this class, explicitly)
        int mutable = Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0;
        return PendingIntent.getBroadcast(context, 11,
                new Intent(context, TaskWidget.class).setAction(ACTION_TOGGLE),
                PendingIntent.FLAG_UPDATE_CURRENT | mutable);
    }
}
