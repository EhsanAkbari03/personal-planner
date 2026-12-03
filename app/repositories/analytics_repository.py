
class AnalyticsRepository:
    def __init__(self, db):
        self.db = db

    
class AnalyticsRepository:
    def __init__(self, db):
        self.db = db

    # Overall success rate from all habit logs
    def get_overall_habit_success(self, user_id):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (
                        WHERE hl.status = 'completed'
                    ) AS completed,
                    COUNT(*) FILTER (
                        WHERE hl.status = 'missed'
                    ) AS missed,
                    COALESCE(
                        ROUND(
                            100.0 * COUNT(*) FILTER (
                                WHERE hl.status = 'completed'
                            ) /
                            NULLIF(
                                COUNT(*) FILTER (
                                    WHERE hl.status IN ('completed', 'missed')
                                ),
                                0
                            ),
                            1
                        ),
                        0
                    ) AS success_rate
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s;
                """,
                (user_id,),
            )
            return cursor.fetchone()

    # Weekly completed habits count
    def get_weekly_completed_habits(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s
                  AND hl.status = 'completed'
                  AND hl.scheduled_date BETWEEN %s AND %s;
                """,
                (user_id, start_date, end_date),
            )
            return cursor.fetchone()[0]

    # Daily habit performance for the weekly chart
    
    def get_weekly_habit_stats(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                WITH days AS (
                    SELECT generate_series(
                        %s::date,
                        %s::date,
                        INTERVAL '1 day'
                    )::date AS day
                ),
                daily_stats AS (
                    SELECT
                        hl.scheduled_date,
                        COUNT(*) FILTER (
                            WHERE hl.status = 'completed'
                        ) AS completed,
                        COUNT(*) FILTER (
                            WHERE hl.status = 'missed'
                        ) AS missed
                    FROM habit_logs hl
                    JOIN habits h ON h.id = hl.habit_id
                    WHERE h.user_id = %s
                    AND hl.scheduled_date BETWEEN %s AND %s
                    GROUP BY hl.scheduled_date
                )
                SELECT
                    days.day,
                    COALESCE(daily_stats.completed, 0) AS completed,
                    COALESCE(daily_stats.missed, 0) AS missed,
                    COALESCE(
                        ROUND(
                            100.0 * COALESCE(daily_stats.completed, 0) /
                            NULLIF(
                                COALESCE(daily_stats.completed, 0) +
                                COALESCE(daily_stats.missed, 0),
                                0
                            )
                        ),
                        0
                    ) AS success_rate
                FROM days
                LEFT JOIN daily_stats
                    ON daily_stats.scheduled_date = days.day
                ORDER BY days.day;
                """,
                (start_date, end_date, user_id, start_date, end_date),
            )

            return cursor.fetchall()


    # Weekly progress for each habit + existing streak_count
    def get_weekly_habits_progress(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    h.id,
                    h.title,
                    h.streak_count,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'completed'
                    ) AS weekly_completed,

                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'missed'
                    ) AS weekly_missed,

                    ROUND(
                        100.0 * COUNT(hl.id) FILTER (
                            WHERE hl.status = 'completed'
                        ) /
                        NULLIF(
                            COUNT(hl.id) FILTER (
                                WHERE hl.status IN ('completed', 'missed')
                            ),
                            0
                        ),
                        1
                    ) AS weekly_success_rate

                FROM habits h
                LEFT JOIN habit_logs hl
                    ON hl.habit_id = h.id
                    AND hl.scheduled_date BETWEEN %s AND %s
                    AND hl.status IN ('completed', 'missed')

                WHERE h.user_id = %s
                  AND h.is_active = TRUE

                GROUP BY h.id, h.title, h.streak_count
                ORDER BY h.id;
                """,
                (start_date, end_date, user_id),
            )
            return cursor.fetchall()



    def get_habit_log_stats(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (
                        WHERE hl.status = 'completed'
                    ) AS completed,
                    COUNT(*) FILTER (
                        WHERE hl.status = 'missed'
                    ) AS missed
                FROM habit_logs hl
                JOIN habits h ON h.id = hl.habit_id
                WHERE h.user_id = %s
                  AND hl.scheduled_date BETWEEN %s AND %s;
                """,
                (user_id, start_date, end_date),
            )
            return cursor.fetchone()

    
    def get_habits_progress(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    h.id,
                    h.title,
                    h.points,
                    COUNT(hl.id) FILTER (
                        WHERE hl.status IN ('completed', 'missed')
                    ) AS total_logs,
                    COUNT(hl.id) FILTER (
                        WHERE hl.status = 'completed'
                    ) AS completed_logs
                FROM habits h
                LEFT JOIN habit_logs hl
                    ON hl.habit_id = h.id
                    AND hl.scheduled_date BETWEEN %s AND %s
                WHERE h.user_id = %s
                AND h.is_active = TRUE
                GROUP BY
                    h.id,
                    h.title,
                    h.points
                ORDER BY h.id;
                """,
                (start_date, end_date, user_id),
            )
            return cursor.fetchall()


    def get_habits_analytics(self, user_id, start_date, end_date):
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    h.id,
                    h.title,
                    h.consistency_score,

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
                AND h.is_active = TRUE

                GROUP BY
                    h.id,
                    h.title,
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