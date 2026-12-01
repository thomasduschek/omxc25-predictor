from src.db import connect


KEYS = {
    "company_market_snapshot": (
        "snapshot_date",
        "ticker",
    ),
    "free_float_snapshot": (
        "as_of_date",
        "ticker",
    ),
    "ownership_positions": (
        "as_of_date",
        "ticker",
        "owner",
        "source",
    ),
    "treasury_shares": (
        "as_of_date",
        "ticker",
        "source",
    ),
    "share_capital_history": (
        "as_of_date",
        "ticker",
        "source",
    ),
    "free_float_source_events": (
        "event_id",
    ),
    "external_free_float_snapshot": (
        "as_of_date",
        "ticker",
        "provider",
    ),
}


def migrate():

    con = connect()

    print("FREE FLOAT DATABASE MIGRATION")
    print("=" * 72)

    try:

        con.execute("BEGIN TRANSACTION")

        existing_tables = {
            row[0]
            for row in con.execute(
                "SHOW TABLES"
            ).fetchall()
        }

        for table, keys in KEYS.items():

            if table not in existing_tables:

                print(
                    f"SKIP | {table}: "
                    "Table does not exist"
                )

                continue

            columns = ", ".join(keys)

            before = con.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

            duplicates = con.execute(f"""
                SELECT {columns}, COUNT(*) AS n
                FROM {table}
                GROUP BY {columns}
                HAVING COUNT(*) > 1
            """).fetchall()

            if duplicates:

                raise RuntimeError(
                    f"{table}: Duplicate keys: "
                    f"{duplicates}"
                )

            null_condition = " OR ".join(
                f"{key} IS NULL"
                for key in keys
            )

            nulls = con.execute(f"""
                SELECT COUNT(*)
                FROM {table}
                WHERE {null_condition}
            """).fetchone()[0]

            if nulls:

                raise RuntimeError(
                    f"{table}: {nulls} missing key values"
                )

            constraints = con.execute("""
                SELECT constraint_column_names
                FROM duckdb_constraints()
                WHERE table_name = ?
                  AND constraint_type IN (
                      'PRIMARY KEY',
                      'UNIQUE'
                  )
            """, [table]).fetchall()

            already_constrained = any(
                set(row[0]) == set(keys)
                for row in constraints
            )

            if not already_constrained:

                index_name = f"uq_{table}"

                con.execute(f"""
                    CREATE UNIQUE INDEX IF NOT EXISTS
                        {index_name}
                    ON {table} ({columns})
                """)

            after = con.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

            if before != after:
                raise RuntimeError(
                    f"{table}: Row count changed"
                )

            print(
                f"PASS | {table:30} | "
                f"{after:5} rows preserved"
            )

        con.execute("COMMIT")

        print()
        print("SUCCESS: Schema migration completed")
        print("All existing data preserved")

    except Exception:

        con.execute("ROLLBACK")
        print("ERROR: Migration rolled back")
        raise

    finally:

        con.close()


if __name__ == "__main__":
    migrate()
