package com.buff_ur_life;

import android.app.PendingIntent;
import android.content.Context;

import com.buff_ur_life.buff_ur_life.R;

/** 行程: today's and the coming days' events, day by day; a tap opens the app. */
public class ScheduleWidget extends BaseWidget {
    static final int DAYS = 7;

    @Override
    String kind() {
        return "events";
    }

    @Override
    String title(WidgetData data) {
        return "行程";
    }

    @Override
    String emptyText() {
        return "這週沒有行程";
    }

    @Override
    int icon() {
        return R.drawable.widget_calendar;
    }

    @Override
    PendingIntent rowTap(Context context) {
        return openApp(context, 0);
    }
}
