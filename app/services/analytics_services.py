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


class AnalyticsService:
    def __init__(self, db):
        self.db = db
        self.repository = AnalyticsRepository(db)

    def _get_habit_streaks(self, user_id: int) -> dict[int, int]:
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, COALESCE(streak_count, 0)
                FROM habits
                WHERE user_id = %s;
                """,
                (user_id,),
            )
            return {row[0]: int(row[1] or 0) for row in cursor.fetchall()}

    def get_weekly_analytics(self, user_id: int):
        # تاریخ امروز بر اساس ساعت تهران
        today = datetime.now(TEHRAN).date()

        # بازه هفت روز اخیر، شامل امروز
        start_date = today - timedelta(days=6)

        # ------------------------------------------
        # 1. آمار تسک‌های هفتگی
        # ------------------------------------------
        task_rows = self.repository.get_weekly_task_stats(
            user_id,
            start_date,
            today,
        )

        tasks_by_date = {
            row[0]: {
                "total": row[1] or 0,
                "completed": row[2] or 0,
            }
            for row in task_rows
        }

        weekly_task_count = sum(
            item["total"]
            for item in tasks_by_date.values()
        )

        # ------------------------------------------
        # 2. پیشرفت روزانه تسک‌ها
        # ------------------------------------------
        weekly_progress = []

        for offset in range(7):
            current_date = start_date + timedelta(days=offset)

            stats = tasks_by_date.get(
                current_date,
                {"total": 0, "completed": 0},
            )

            total = stats["total"]
            completed = stats["completed"]

            progress = round(completed / total * 100) if total > 0 else 0

            day_label = (
                "امروز"
                if current_date == today
                else PERSIAN_DAYS[current_date.weekday()]
            )

            weekly_progress.append({
                "date": current_date.isoformat(),
                "day": day_label,
                "progress": progress,
            })

        # ------------------------------------------
        # 3. درصد موفقیت عادت‌ها
        # ------------------------------------------
        log_stats = self.repository.get_habit_log_stats(
            user_id,
            start_date,
            today,
        )

        completed_logs = (log_stats[0] or 0) if log_stats else 0
        missed_logs = (log_stats[1] or 0) if log_stats else 0
        total_logs = completed_logs + missed_logs

        success_rate = (
            round(completed_logs / total_logs * 100)
            if total_logs > 0
            else 0
        )

        # ------------------------------------------
        # 4. آمار کلی و هفتگی هر عادت (هماهنگ با مدل اندروید)
        # ------------------------------------------
        habit_rows = self.repository.get_habits_analytics(
            user_id,
            start_date,
            today,
        )
        streak_by_habit = self._get_habit_streaks(user_id)

        habits = []

        for row in habit_rows:
            (
                habit_id,
                title,
                consistency_score,
                total_sessions,
                completed_sessions,
                missed_sessions,
                weekly_completed,
                weekly_missed,
            ) = row

            consistency_score = consistency_score if consistency_score is not None else 0
            total_sessions = total_sessions or 0
            completed_sessions = completed_sessions or 0
            missed_sessions = missed_sessions or 0
            weekly_completed = weekly_completed or 0
            weekly_missed = weekly_missed or 0

            weekly_total = weekly_completed + weekly_missed

            weekly_success_rate = (
                round(weekly_completed / weekly_total * 100)
                if weekly_total > 0
                else 0
            )

            overall_success_rate = (
                round(completed_sessions / total_sessions * 100)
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
                "streak_count": streak_by_habit.get(habit_id, 0),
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
            "weekly_habit_stats": {
                "total_sessions": total_logs,
                "completed": completed_logs,
                "missed": missed_logs,
                "success_rate": success_rate,
            },
            "weekly_task_count": weekly_task_count,
            "weekly_progress": weekly_progress,
            "habits": habits,
        }
