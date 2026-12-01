import psycopg

POSTGRES_URL = "postgresql://postgres:futOnc9vCcHYLp4wMR6l@remote-pishgaman.runflare.com:31589/habitodbhtr_db"

try:
    with psycopg.connect(POSTGRES_URL) as conn:
        with conn.cursor() as cur:

            cur.execute("""
                SELECT h.*
                FROM habits h
                JOIN users u ON u.id = h.user_id
                WHERE u.email = %s;
            """, ("ehsan.akbajj@gmail.com",))

            rows = cur.fetchall()
            columns = [desc.name for desc in cur.description]

            print("\n========== USER HABITS ==========\n")

            if not rows:
                print("No habits found for this email.")
            else:
                for index, row in enumerate(rows, start=1):
                    print(f"\nHabit #{index}")
                    print("-" * 40)

                    for column, value in zip(columns, row):
                        print(f"{column}: {value}")

            print("\n========== END ==========\n")

except Exception as e:
    print("Database error:", e)


POSTGRES_URL = "postgresql://postgres:futOnc9vCcHYLp4wMR6l@remote-pishgaman.runflare.com:31589/habitodbhtr_db"

