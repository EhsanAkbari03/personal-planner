
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.repositories.analytics_repository import AnalyticsRepository


TEHRAN = ZoneInfo("Asia/Tehran")

PERSIAN_DAYS = {
    0: "ش",  # شنبه
    1: "ی",  # یکشنه
    2: "د",  # دوشنبه
    3: "س",  # سشنبه
    4: "چ",  # چهارشنبه
    5: "پ",  # پنجشنبه
    6: "ج",  # جمعه
}


class AnalyticsService:
    def __init__(self, db):
        self.repository = AnalyticsRepository(db)

    
    def get_weekly_analytics(self, user_id: int):
        today = datetime.now(TEHRAN).date()
        start_date = today - timedelta(days=6)

        # 1. Overall success rate from all habit logs
        overall_stats = self.repository.get_overall_habit_success(user_id)

        overall_completed = overall_stats[0] or 0
        overall_missed = overall_stats[1] or 0
        overall_success_rate = overall_stats[2] or 0

        # 2. Weekly completed habits count
        weekly_completed_count = (
            self.repository.get_weekly_completed_habits(
                user_id,
                start_date,
                today,
            )
        )

        # 3. Daily weekly performance
        daily_rows = self.repository.get_weekly_habit_stats(
            user_id,
            start_date,
            today,
        )

        weekly_progress = []
        weekly_completed = 0
        weekly_missed = 0

        persian_days = {
            5: "ش",
            6: "ی",
            0: "د",
            1: "س",
            2: "چ",
            3: "پ",
            4: "ج",
        }

        for row in daily_rows:
            current_date = row[0]
            completed = row[1] or 0
            missed = row[2] or 0
            progress = row[3] or 0

            weekly_completed += completed
            weekly_missed += missed

            day_label = (
                "امروز"
                if current_date == today
                else persian_days[current_date.weekday()]
            )

            weekly_progress.append({
                "date": current_date.isoformat(),
                "day": day_label,
                "completed": completed,
                "missed": missed,
                "progress": progress,
            })

        weekly_total = weekly_completed + weekly_missed

        weekly_success_rate = (
            round(weekly_completed / weekly_total * 100)
            if weekly_total > 0
            else 0
        )

        # 4. Weekly progress and streak for each habit
        habit_rows = self.repository.get_weekly_habits_progress(
            user_id,
            start_date,
            today,
        )

        habits = []

        for row in habit_rows:
            (
                habit_id,
                title,
                streak_count,
                habit_completed,
                habit_missed,
                habit_success_rate,
            ) = row

            habits.append({
                "id": habit_id,
                "name": title,
                "streak": streak_count or 0,
                "weekly": {
                    "completed": habit_completed or 0,
                    "missed": habit_missed or 0,
                    "success_rate": habit_success_rate,
            },
            })

        # 5. Final API response
        return {
            "success_rate": overall_success_rate,

            "overall_habit_stats": {
                "completed": overall_completed,
                "missed": overall_missed,
                "success_rate": overall_success_rate,
            },

            "weekly_habit_stats": {
                "total_sessions": weekly_total,
                "completed": weekly_completed,
                "missed": weekly_missed,
                "success_rate": weekly_success_rate,
            },

            "weekly_task_count": weekly_completed_count,
            "weekly_progress": weekly_progress,
            "habits": habits,
        }
