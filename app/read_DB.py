import psycopg

POSTGRES_URL = "postgresql://postgres:futOnc9vCcHYLp4wMR6l@remote-pishgaman.runflare.com:31589/habitodbhtr_db"

try:
    with psycopg.connect(POSTGRES_URL) as conn:
        with conn.cursor() as cur:

            cur.execute("""
                ALTER TABLE habits
                ADD COLUMN IF NOT EXISTS estimated_duration_minutes
                INTEGER DEFAULT 60;
            """)

        conn.commit()

    print("Column added successfully!")

except Exception as e:
    print("Database error:", e)


POSTGRES_URL = "postgresql://postgres:futOnc9vCcHYLp4wMR6l@remote-pishgaman.runflare.com:31589/habitodbhtr_db"

