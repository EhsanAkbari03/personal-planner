class AnalyticsRepository:
    def __init__(self, db):
        self.db = db

    # آمار روزانه تسک‌های عادی در بازه هفتگی (بر اساس تاریخ start_at)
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

    # آمار روزانه لاگ عادت‌ها در بازه هفتگی
    def get_weekly_habit_daily_stats(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    hl.scheduled_date,
                    COUNT(*) FILTER (WHERE hl.status = 'completed') AS completed,
                    COUNT(*) FILTER (WHERE hl.status = 'missed') AS missed
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s
                  AND hl.scheduled_date BETWEEN %s AND %s
                GROUP BY hl.scheduled_date
                ORDER BY hl.scheduled_date;
                """,
                (user_id, start_date, end_date),
            )
            return cursor.fetchall()

    # مجموع لاگ‌های انجام‌شده و ازدست‌رفته عادت‌ها در بازه هفتگی
    def get_habit_log_stats(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE hl.status = 'completed') AS completed,
                    COUNT(*) FILTER (WHERE hl.status = 'missed') AS missed
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s
                  AND hl.scheduled_date BETWEEN %s AND %s;
                """,
                (user_id, start_date, end_date),
            )
            return cursor.fetchone()

    # آمار کلی موفقیت عادت‌ها در تمام زمان‌ها
    def get_overall_habit_success(self, user_id):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE hl.status = 'completed') AS completed,
                    COUNT(*) FILTER (WHERE hl.status = 'missed') AS missed
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s;
                """,
                (user_id,),
            )
            return cursor.fetchone()

    # آمار کامل هر عادت همراه با streak_count و عملکرد هفتگی/کلی
    def get_habits_analytics(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    h.id,
                    h.title,
                    COALESCE(h.streak_count, 0) AS streak_count,
                    COALESCE(h.consistency_score, 0) AS consistency_score,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status IN ('completed', 'missed')
                    ) AS total_sessions,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'completed'
                    ) AS completed_sessions,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'missed'
                    ) AS missed_sessions,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'completed'
                          AND hl.scheduled_date BETWEEN %s AND %s
                    ) AS weekly_completed,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'missed'
                          AND hl.scheduled_date BETWEEN %s AND %s
                    ) AS weekly_missed

                FROM habits h
                LEFT JOIN habit_logs hl
                    ON hl.habit_id = h.id

                WHERE h.user_id = %s
                  AND COALESCE(h.active, TRUE) = TRUE
                  AND COALESCE(h.is_active, TRUE) = TRUE

                GROUP BY
                    h.id,
                    h.title,
                    h.streak_count,
                    h.consistency_score

                ORDER BY h.id;
                """,
                (
                    start_date,
                    end_date,
                    start_date,
                    end_date,
                    user_id,
                ),
            )
            return cursor.fetchall()
