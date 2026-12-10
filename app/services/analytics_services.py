from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.repositories.analytics_repository import AnalyticsRepository


TEHRAN = ZoneInfo("Asia/Tehran")

# نگاشت دقیق بر اساس خروجی استاندارد date.weekday() در پایتون (0 = دوشنبه تا 6 = یک‌شنبه)
PERSIAN_DAYS = {
    0: "د",  # دوشنبه
    1: "س",  # سه‌شنبه
    2: "چ",  # چهارشنبه
    3: "پ",  # پنج‌شنبه
    4: "ج",  # جمعه
    5: "ش",  # شنبه
    6: "ی",  # یک‌شنبه
}
# آپدیت برای نشستن روی سرور


class AnalyticsService:
    def __init__(self, db):
        self.db = db
        self.repository = AnalyticsRepository(db)

    def get_weekly_analytics(self, user_id: int):
        today = datetime.now(TEHRAN).date()
        start_date = today - timedelta(days=6)

        # ------------------------------------------
        # 1. آمار تسک‌های عادی و عادت‌ها به تفکیک روز
        # ------------------------------------------
        task_rows = self.repository.get_weekly_task_stats(user_id, start_date, today)
        tasks_by_date = {
            row[0]: {
                "total": int(row[1] or 0),
                "completed": int(row[2] or 0),
            }
            for row in task_rows
        }

        habit_daily_rows = self.repository.get_weekly_habit_daily_stats(user_id, start_date, today)
        habits_by_date = {
            row[0]: {
                "completed": int(row[1] or 0),
                "missed": int(row[2] or 0),
            }
            for row in habit_daily_rows
        }

        weekly_task_count = sum(item["total"] for item in tasks_by_date.values())
        weekly_completed_tasks = sum(item["completed"] for item in tasks_by_date.values())

        # ------------------------------------------
        # 2. پیشرفت روزانه (ترکیب تسک‌ها + عادت‌های هر روز)
        # ------------------------------------------
        weekly_progress = []

        for offset in range(7):
            current_date = start_date + timedelta(days=offset)

            t_stats = tasks_by_date.get(current_date, {"total": 0, "completed": 0})
            h_stats = habits_by_date.get(current_date, {"completed": 0, "missed": 0})

            day_completed = t_stats["completed"] + h_stats["completed"]
            day_missed = (t_stats["total"] - t_stats["completed"]) + h_stats["missed"]
            day_total = day_completed + day_missed

            progress = int(round(day_completed / day_total * 100)) if day_total > 0 else 0

            day_label = (
                "امروز"
                if current_date == today
                else PERSIAN_DAYS[current_date.weekday()]
            )

            weekly_progress.append({
                "date": current_date.isoformat(),
                "day": day_label,
                "completed": day_completed,
                "missed": day_missed,
                "progress": progress,
            })

        # ------------------------------------------
        # 3. نرخ موفقیت کلی هفته (ترکیب تسک‌ها و عادت‌ها)
        # ------------------------------------------
        log_stats = self.repository.get_habit_log_stats(user_id, start_date, today)
        completed_logs = int(log_stats[0] or 0) if log_stats else 0
        missed_logs = int(log_stats[1] or 0) if log_stats else 0
        total_logs = completed_logs + missed_logs

        weekly_habit_success_rate = (
            int(round(completed_logs / total_logs * 100))
            if total_logs > 0
            else 0
        )

        combined_completed = weekly_completed_tasks + completed_logs
        combined_total = weekly_task_count + total_logs
        success_rate = (
            int(round(combined_completed / combined_total * 100))
            if combined_total > 0
            else 0
        )

        overall_stats = self.repository.get_overall_habit_success(user_id)
        overall_completed = int(overall_stats[0] or 0) if overall_stats else 0
        overall_missed = int(overall_stats[1] or 0) if overall_stats else 0
        overall_total = overall_completed + overall_missed
        overall_habit_rate = (
            int(round(overall_completed / overall_total * 100))
            if overall_total > 0
            else 0
        )

        # ------------------------------------------
        # 4. آمار هر عادت (هماهنگ با HabitProgressResult در اندروید)
        # ------------------------------------------
        habit_rows = self.repository.get_habits_analytics(user_id, start_date, today)
        habits = []

        for row in habit_rows:
            (
                habit_id,
                title,
                streak_count,
                consistency_score,
                total_sessions,
                completed_sessions,
                missed_sessions,
                weekly_completed,
                weekly_missed,
            ) = row

            streak_count = int(streak_count or 0)
            consistency_score = int(consistency_score or 0)
            total_sessions = int(total_sessions or 0)
            completed_sessions = int(completed_sessions or 0)
            missed_sessions = int(missed_sessions or 0)
            weekly_completed = int(weekly_completed or 0)
            weekly_missed = int(weekly_missed or 0)

            weekly_total = weekly_completed + weekly_missed

            weekly_success_rate = (
                int(round(weekly_completed / weekly_total * 100))
                if weekly_total > 0
                else 0
            )

            overall_success_rate = (
                int(round(completed_sessions / total_sessions * 100))
                if total_sessions > 0
                else 0
            )

            habit_progress = (
                weekly_success_rate
                if weekly_total > 0
                else overall_success_rate
            )

            habits.append({
                "id": habit_id,
                "name": title,
                "progress": habit_progress,
                "streak_count": streak_count,
                "consistency_score": consistency_score,
                "total_sessions": total_sessions,
                "completed_sessions": completed_sessions,
                "missed_sessions": missed_sessions,
                "overall_success_rate": overall_success_rate,
                "weekly": {
                    "total_sessions": weekly_total,
                    "completed": weekly_completed,
                    "missed": weekly_missed,
                    "success_rate": weekly_success_rate,
                },
            })

        # ------------------------------------------
        # 5. خروجی نهایی API
        # ------------------------------------------
        return {
            "success_rate": success_rate,
            "overall_habit_stats": {
                "completed": overall_completed,
                "missed": overall_missed,
                "success_rate": overall_habit_rate,
            },
            "weekly_habit_stats": {
                "total_sessions": total_logs,
                "completed": completed_logs,
                "missed": missed_logs,
                "success_rate": weekly_habit_success_rate,
            },
            "weekly_task_count": weekly_task_count,
            "weekly_progress": weekly_progress,
            "habits": habits,
        }
