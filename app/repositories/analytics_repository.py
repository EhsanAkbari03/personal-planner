class AnalyticsRepository:
    def __init__(self, db):
        self.db = db

    def _habits_has_created_at(self) -> bool:
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'habits'
                  AND column_name = 'created_at'
                LIMIT 1;
                """
            )
            return cursor.fetchone() is not None

    # آمار روزانه تسک‌های عادی در بازه هفتگی
    def get_weekly_task_stats(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    start_at::date AS task_date,
                    COUNT(*) AS total_tasks,
                    COUNT(*) FILTER (WHERE status = 'completed') AS completed_tasks
                FROM tasks
                WHERE user_id = %s
                  AND start_at IS NOT NULL
                  AND start_at::date BETWEEN %s AND %s
                GROUP BY start_at::date
                ORDER BY task_date;
                """,
                (user_id, start_date, end_date),
            )
            return cursor.fetchall()

    # لیست عادت‌های فعال همراه با برنامه تکرار و تاریخ ایجاد
    def get_active_habits_with_schedule(self, user_id):
        created_at_expr = "h.created_at" if self._habits_has_created_at() else "NULL::timestamp"
        with self.db.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT
                    h.id,
                    h.title,
                    COALESCE(h.streak_count, 0) AS streak_count,
                    COALESCE(h.consistency_score, 0) AS consistency_score,
                    h.weekdays,
                    h.frequency_type,
                    h.day_of_month,
                    h.last_completed_date,
                    {created_at_expr} AS created_at
                FROM habits h
                WHERE h.user_id = %s
                  AND COALESCE(h.active, TRUE) = TRUE
                  AND COALESCE(h.is_active, TRUE) = TRUE
                ORDER BY h.id;
                """,
                (user_id,),
            )
            return cursor.fetchall()

    # ریزِ لاگ عادت‌ها در بازه هفتگی (برای ترکیب دقیق با جلسات برنامه‌ریزی‌شده)
    def get_habit_logs_in_range(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    hl.habit_id,
                    hl.scheduled_date,
                    hl.status
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s
                  AND hl.scheduled_date BETWEEN %s AND %s
                  AND hl.status IN ('completed', 'missed');
                """,
                (user_id, start_date, end_date),
            )
            return cursor.fetchall()

    # خلاصه کل تاریخچه لاگ‌ها به تفکیک هر عادت (برای آمار کلی و قدیمی‌ترین تاریخ)
    def get_habit_all_time_summary(self, user_id):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    hl.habit_id,
                    MIN(hl.scheduled_date) AS earliest_date,
                    COUNT(*) FILTER (WHERE hl.status = 'completed') AS completed_sessions,
                    COUNT(*) FILTER (WHERE hl.status = 'missed') AS missed_sessions
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s
                  AND hl.status IN ('completed', 'missed')
                GROUP BY hl.habit_id;
                """,
                (user_id,),
            )
            return cursor.fetchall()