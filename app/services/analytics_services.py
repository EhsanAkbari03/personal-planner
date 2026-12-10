from datetime import date, datetime, timedelta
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


def _backend_weekday(d: date) -> int:
    """تبدیل weekday پایتون به فرمت بک‌اند/اندروید (شنبه=0، یک‌شنبه=1، ...، جمعه=6)."""
    return (d.weekday() + 2) % 7


def _gregorian_to_jalali_day(d: date) -> int:
    """محاسبه روزِ ماه شمسی بدون نیاز به کتابخانه خارجی (برای عادت‌های ماهانه)."""
    gy, gm, gd = d.year, d.month, d.day
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    days %= 12053
    days %= 1461
    if days > 365:
        days = (days - 1) % 365
    if days < 186:
        return 1 + (days % 31)
    return 1 + ((days - 186) % 30)


def _to_tehran_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(TEHRAN).date()
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _normalize_weekdays(raw_weekdays) -> set[int]:
    if not raw_weekdays:
        return set()
    result = set()
    for item in raw_weekdays:
        try:
            result.add(int(item))
        except (TypeError, ValueError):
            continue
    return result


def _is_habit_scheduled_on(habit: dict, target_date: date) -> bool:
    freq = (habit["frequency_type"] or "").strip().lower()
    weekdays = habit["weekdays"]
    day_of_month = habit["day_of_month"]

    if freq == "daily" and not weekdays:
        return True
    if freq == "monthly" and day_of_month is not None:
        try:
            return _gregorian_to_jalali_day(target_date) == int(day_of_month)
        except (TypeError, ValueError):
            return False
    if weekdays:
        return _backend_weekday(target_date) in weekdays
    return freq == "daily"


class AnalyticsService:
    def __init__(self, db):
        self.db = db
        self.repository = AnalyticsRepository(db)

    def get_weekly_analytics(self, user_id: int):
        today = datetime.now(TEHRAN).date()
        start_date = today - timedelta(days=6)

        # ------------------------------------------
        # 1. دریافت تسک‌های عادی، عادت‌های فعال و لاگ‌ها
        # ------------------------------------------
        task_rows = self.repository.get_weekly_task_stats(user_id, start_date, today)
        tasks_by_date = {
            row[0]: {
                "total": int(row[1] or 0),
                "completed": int(row[2] or 0),
            }
            for row in task_rows
        }

        habit_rows = self.repository.get_active_habits_with_schedule(user_id)
        weekly_log_rows = self.repository.get_habit_logs_in_range(user_id, start_date, today)
        all_time_rows = self.repository.get_habit_all_time_summary(user_id)

        logs_by_habit_date: dict[tuple[int, date], str] = {}
        for h_id, s_date, status in weekly_log_rows:
            if s_date is not None:
                logs_by_habit_date[(h_id, s_date)] = status

        all_time_by_habit: dict[int, dict] = {}
        for h_id, earliest_date, comp, miss in all_time_rows:
            all_time_by_habit[h_id] = {
                "earliest_date": _to_tehran_date(earliest_date),
                "completed": int(comp or 0),
                "missed": int(miss or 0),
            }

        active_habits = []
        for row in habit_rows:
            (
                habit_id,
                title,
                streak_count,
                consistency_score,
                raw_weekdays,
                frequency_type,
                day_of_month,
                last_completed_date,
                created_at,
            ) = row

            created_date = _to_tehran_date(created_at)
            last_done_date = _to_tehran_date(last_completed_date)
            earliest_log_date = all_time_by_habit.get(habit_id, {}).get("earliest_date")

            # جلوگیری از منفی شدن روزهای قبل از ایجاد عادت
            candidate_dates = [d for d in (created_date, earliest_log_date, last_done_date) if d is not None]
            effective_start = min(candidate_dates) if candidate_dates else today

            active_habits.append({
                "id": habit_id,
                "title": title,
                "streak_count": int(streak_count or 0),
                "consistency_score": int(consistency_score or 0),
                "weekdays": _normalize_weekdays(raw_weekdays),
                "frequency_type": frequency_type,
                "day_of_month": day_of_month,
                "last_completed_date": last_done_date,
                "effective_start": effective_start,
            })

        # ------------------------------------------
        # 2. محاسبه پیشرفت روزانه (ترکیب تسک‌ها + عادت‌های برنامه‌ریزی‌شده و انجام‌شده)
        # ------------------------------------------
        weekly_progress = []
        habit_weekly_completed = {h["id"]: 0 for h in active_habits}
        habit_weekly_missed = {h["id"]: 0 for h in active_habits}

        total_weekly_habit_completed = 0
        total_weekly_habit_missed = 0

        for offset in range(7):
            current_date = start_date + timedelta(days=offset)

            t_stats = tasks_by_date.get(current_date, {"total": 0, "completed": 0})
            day_task_completed = t_stats["completed"]
            day_task_missed = max(0, t_stats["total"] - t_stats["completed"])

            day_habit_completed = 0
            day_habit_missed = 0

            for habit in active_habits:
                h_id = habit["id"]
                log_status = logs_by_habit_date.get((h_id, current_date))

                # پشتیبانی از عادت‌هایی که با /complete تیک خورده‌اند و هنوز لاگ ندارند
                if log_status is None and habit["last_completed_date"] == current_date:
                    log_status = "completed"

                is_scheduled = (
                    current_date >= habit["effective_start"]
                    and _is_habit_scheduled_on(habit, current_date)
                )

                if log_status == "completed":
                    day_habit_completed += 1
                    habit_weekly_completed[h_id] += 1
                elif log_status == "missed" or is_scheduled:
                    day_habit_missed += 1
                    habit_weekly_missed[h_id] += 1

            total_weekly_habit_completed += day_habit_completed
            total_weekly_habit_missed += day_habit_missed

            day_completed = day_task_completed + day_habit_completed
            day_missed = day_task_missed + day_habit_missed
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
                "task_completed": day_task_completed,
                "task_total": t_stats["total"],
                "habit_completed": day_habit_completed,
                "habit_total": day_habit_completed + day_habit_missed,
                "progress": progress,
            })

        # ------------------------------------------
        # 3. نرخ موفقیت و شمارش کل هفته (تسک‌ها + عادت‌ها)
        # ------------------------------------------
        weekly_regular_task_count = sum(item["total"] for item in tasks_by_date.values())
        weekly_completed_tasks = sum(item["completed"] for item in tasks_by_date.values())
        weekly_habit_total = total_weekly_habit_completed + total_weekly_habit_missed

        weekly_habit_success_rate = (
            int(round(total_weekly_habit_completed / weekly_habit_total * 100))
            if weekly_habit_total > 0
            else 0
        )

        combined_completed = weekly_completed_tasks + total_weekly_habit_completed
        combined_total = weekly_regular_task_count + weekly_habit_total
        success_rate = (
            int(round(combined_completed / combined_total * 100))
            if combined_total > 0
            else 0
        )

        overall_completed = sum(v["completed"] for v in all_time_by_habit.values())
        overall_missed = sum(v["missed"] for v in all_time_by_habit.values())
        overall_total = overall_completed + overall_missed
        overall_habit_rate = (
            int(round(overall_completed / overall_total * 100))
            if overall_total > 0
            else 0
        )

        # ------------------------------------------
        # 4. آمار هر عادت (هماهنگ با بخش پایینی AnalyticsScreen)
        # ------------------------------------------
        habits = []
        for habit in active_habits:
            h_id = habit["id"]
            w_comp = habit_weekly_completed[h_id]
            w_miss = habit_weekly_missed[h_id]
            w_total = w_comp + w_miss

            all_info = all_time_by_habit.get(h_id, {"completed": 0, "missed": 0})
            all_comp = max(all_info["completed"], w_comp)
            all_miss = max(all_info["missed"], w_miss)
            all_total = all_comp + all_miss

            weekly_success_rate = int(round(w_comp / w_total * 100)) if w_total > 0 else 0
            overall_success_rate = int(round(all_comp / all_total * 100)) if all_total > 0 else 0

            habits.append({
                "id": h_id,
                "name": habit["title"],
                "progress": weekly_success_rate if w_total > 0 else overall_success_rate,
                "streak_count": habit["streak_count"],
                "consistency_score": habit["consistency_score"],
                "total_sessions": all_total,
                "completed_sessions": all_comp,
                "missed_sessions": all_miss,
                "overall_success_rate": overall_success_rate,
                "weekly": {
                    "total_sessions": w_total,
                    "completed": w_comp,
                    "missed": w_miss,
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
                "total_sessions": weekly_habit_total,
                "completed": total_weekly_habit_completed,
                "missed": total_weekly_habit_missed,
                "success_rate": weekly_habit_success_rate,
            },
            "weekly_task_count": combined_total,
            "weekly_regular_task_count": weekly_regular_task_count,
            "weekly_progress": weekly_progress,
            "habits": habits,
        }