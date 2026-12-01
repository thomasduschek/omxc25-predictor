
import hashlib
import json

from datetime import date, datetime, timezone

import pandas as pd

from src.db import connect


MODEL_VERSION = "2026.1"


def init_archive(con):
    """
    Create the forecast archive if it does not exist.
    """

    con.execute("""
        CREATE TABLE IF NOT EXISTS forecast_snapshots (
            snapshot_id VARCHAR PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL,
            period_id VARCHAR NOT NULL,
            methodology VARCHAR NOT NULL,
            calculation_mode VARCHAR NOT NULL,
            market_cutoff DATE NOT NULL,
            free_float_date DATE,
            model_version VARCHAR NOT NULL,
            payload JSON NOT NULL
        )
    """)


def serialize_value(value):

    if isinstance(value, pd.DataFrame):
        return json.loads(
            value.to_json(
                orient="records",
                date_format="iso",
                double_precision=15,
            )
        )

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, set):
        return sorted(value)

    if hasattr(value, "item"):
        return value.item()

    raise TypeError(
        f"Unsupported type: {type(value)}"
    )


def save_forecast(result):
    """
    Archive a forecast or historical reconstruction.

    Identical results are not stored twice.
    Existing snapshots are never overwritten.
    """

    mode = result.get("calculation_mode")

    if mode not in (
        "forecast",
        "reconstruction",
    ):
        raise ValueError(
            "Only forecasts and reconstructions "
            "can be archived."
        )

    archive_data = {
        **result,
        "model_version": MODEL_VERSION,
    }

    payload = json.dumps(
        archive_data,
        default=serialize_value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
    )

    snapshot_id = hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()

    con = connect()

    try:
        init_archive(con)

        inserted = con.execute(
            """
            INSERT INTO forecast_snapshots (
                snapshot_id,
                created_at,
                period_id,
                methodology,
                calculation_mode,
                market_cutoff,
                free_float_date,
                model_version,
                payload
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT (snapshot_id)
            DO NOTHING

            RETURNING snapshot_id
            """,
            [
                snapshot_id,
                datetime.now(timezone.utc),
                result["period_id"],
                result["methodology"],
                mode,
                result["market_cutoff"],
                result.get("free_float_date"),
                MODEL_VERSION,
                payload,
            ],
        ).fetchone()

        return {
            "snapshot_id": snapshot_id,
            "created": inserted is not None,
        }

    finally:
        con.close()


def list_snapshots(period_id=None):
    """
    List archived snapshots without loading
    the complete calculation payload.
    """

    con = connect()

    try:
        init_archive(con)

        sql = """
            SELECT
                snapshot_id,
                created_at,
                period_id,
                methodology,
                calculation_mode,
                market_cutoff,
                free_float_date,
                model_version
            FROM forecast_snapshots
        """

        params = []

        if period_id is not None:
            sql += " WHERE period_id = ?"
            params.append(period_id)

        sql += """
            ORDER BY
                market_cutoff DESC,
                created_at DESC
        """

        return con.execute(
            sql,
            params,
        ).df()

    finally:
        con.close()


def load_snapshot(snapshot_id):
    """
    Load the original archived calculation.
    """

    con = connect()

    try:
        init_archive(con)

        row = con.execute(
            """
            SELECT payload
            FROM forecast_snapshots
            WHERE snapshot_id = ?
            """,
            [snapshot_id],
        ).fetchone()

        if row is None:
            raise RuntimeError(
                "Forecast snapshot not found."
            )

        result = json.loads(row[0])

        for key in [
            "table",
            "battle",
            "entrants",
            "exits",
            "challengers",
        ]:
            if key in result:
                result[key] = pd.DataFrame(
                    result[key]
                )

        return result

    finally:
        con.close()