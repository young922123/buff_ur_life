package com.buff_ur_life;

import android.content.Context;
import android.content.Intent;
import android.graphics.Paint;
import android.view.View;
import android.widget.RemoteViews;
import android.widget.RemoteViewsService;

import com.buff_ur_life.buff_ur_life.R;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** Fills the widgets' lists: today's tasks, or the week's events under their days. */
public class WidgetListService extends RemoteViewsService {
    @Override
    public RemoteViewsFactory onGetViewFactory(Intent intent) {
        return new Rows(getApplicationContext(), "tasks".equals(intent.getStringExtra("kind")));
    }

    private static class Rows implements RemoteViewsFactory {
        private final Context context;
        private final boolean tasks;
        private WidgetData data;
        private List<Object> rows = new ArrayList<>();  // JSONObject = item, String = day

        Rows(Context context, boolean tasks) {
            this.context = context;
            this.tasks = tasks;
        }

        @Override
        public void onDataSetChanged() {
            data = new WidgetData(context);
            List<Object> fresh = new ArrayList<>();
            if (tasks) {
                fresh.addAll(data.items("tasks", WidgetData.dayKey(0)));
            } else {
                for (int i = 0; i < ScheduleWidget.DAYS; i++) {
                    List<JSONObject> events = data.items("events", WidgetData.dayKey(i));
                    if (!events.isEmpty()) {
                        String day = events.get(0).optString("label");
                        fresh.add(i == 0 ? "今天  " + day : i == 1 ? "明天  " + day : day);
                        fresh.addAll(events);
                    }
                }
            }
            rows = fresh;
        }

        @Override
        public RemoteViews getViewAt(int position) {
            if (position >= rows.size()) {
                return null;
            }
            Object row = rows.get(position);
            if (row instanceof String) {
                RemoteViews day = new RemoteViews(context.getPackageName(), R.layout.widget_day);
                day.setTextViewText(R.id.widget_day, (String) row);
                day.setTextColor(R.id.widget_day, data.color("sub", "#8A8178"));
                return day;
            }
            JSONObject item = (JSONObject) row;
            boolean done = tasks && data.done(item);
            RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.widget_row);
            views.setInt(R.id.widget_row_background, "setColorFilter", data.color("card", "#FFFFFF"));
            views.setInt(R.id.widget_row_dot, "setColorFilter", item.optInt("dot"));
            views.setTextViewText(R.id.widget_row_title, item.optString("title"));
            views.setTextColor(R.id.widget_row_title,
                    done ? data.color("sub", "#8A8178") : data.color("title", "#111111"));
            views.setInt(R.id.widget_row_title, "setPaintFlags",
                    Paint.ANTI_ALIAS_FLAG | (done ? Paint.STRIKE_THRU_TEXT_FLAG : 0));
            String sub = item.optString("sub");
            views.setTextViewText(R.id.widget_row_sub, sub);
            views.setTextColor(R.id.widget_row_sub, data.color("sub", "#8A8178"));
            views.setViewVisibility(R.id.widget_row_sub, sub.isEmpty() ? View.GONE : View.VISIBLE);
            views.setViewVisibility(R.id.widget_row_check, tasks ? View.VISIBLE : View.GONE);
            views.setImageViewResource(R.id.widget_row_check,
                    done ? R.drawable.widget_checked : R.drawable.widget_unchecked);
            views.setInt(R.id.widget_row_check, "setColorFilter", data.color("accent", "#A8B795"));
            views.setContentDescription(R.id.widget_row_check, done ? "已完成" : "未完成");
            Intent tap = new Intent();
            if (tasks) {
                tap.putExtra("id", item.optString("id"));
            }
            views.setOnClickFillInIntent(R.id.widget_row, tap);
            return views;
        }

        @Override
        public int getCount() {
            return rows.size();
        }

        @Override
        public int getViewTypeCount() {
            return 2;
        }

        @Override
        public long getItemId(int position) {
            return position;
        }

        @Override
        public boolean hasStableIds() {
            return false;
        }

        @Override
        public RemoteViews getLoadingView() {
            return null;
        }

        @Override
        public void onCreate() {
        }

        @Override
        public void onDestroy() {
        }
    }
}
