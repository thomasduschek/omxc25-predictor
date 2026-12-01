
import pandas as pd
import streamlit as st

from src.forecast_archive import (
    list_snapshots,
    load_snapshot,
)


def render_forecast_archive(period_id):

    st.divider()

    st.header("Prognosearkiv")

    snapshots = list_snapshots(period_id)

    if snapshots.empty:

        st.info(
            "Der findes endnu ingen arkiverede "
            "beregninger for denne referenceperiode."
        )

        return

    snapshots = snapshots.copy()

    snapshots["snapshot_label"] = (
        snapshots.apply(
            lambda row: (
                f"{row['market_cutoff']:%d-%m-%Y}"
                f" | {row['calculation_mode']}"
                f" | Model {row['model_version']}"
                f" | {str(row['created_at'])}"
            ),
            axis=1,
        )
    )

    forecast_count = int(
        (
            snapshots["calculation_mode"]
            == "forecast"
        ).sum()
    )

    reconstruction_count = int(
        (
            snapshots["calculation_mode"]
            == "reconstruction"
        ).sum()
    )

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Arkiverede prognoser",
        forecast_count,
    )

    c2.metric(
        "Arkiverede rekonstruktioner",
        reconstruction_count,
    )

    c3.metric(
        "Seneste arkiverede handelsdato",
        snapshots["market_cutoff"]
        .max()
        .strftime("%d-%m-%Y"),
    )

    archive_tab, trend_tab = st.tabs(
        [
            "Arkiveret beregning",
            "Historisk prognoseudvikling",
        ]
    )

    # =====================================================
    # ARCHIVED SNAPSHOT
    # =====================================================

    with archive_tab:

        selected_id = st.selectbox(
            "Vælg arkiveret beregning",
            snapshots["snapshot_id"].tolist(),
            format_func=lambda snapshot_id: (
                snapshots.loc[
                    snapshots["snapshot_id"]
                    == snapshot_id,
                    "snapshot_label",
                ].iloc[0]
            ),
            key=f"archive_snapshot_{period_id}",
        )

        result = load_snapshot(selected_id)

        mode = result.get(
            "calculation_mode"
        )

        st.caption(
            f"Referenceperiode: {result['period_id']} · "
            f"Handelsdata til: {result['market_cutoff']} · "
            f"Free float: {result['free_float_date']} · "
            f"Modelversion: {result['model_version']}"
        )

        if mode == "reconstruction":

            st.warning(
                "Dette er en arkiveret historisk "
                "rekonstruktion, ikke en original "
                "prognose fra før indeksrevisionen."
            )

        f1, f2, f3, f4 = st.columns(4)

        f1.metric(
            "Projected #25",
            result["projected_cutoff_ticker"],
        )

        f2.metric(
            "Projected #26",
            result["projected_first_out_ticker"],
        )

        f3.metric(
            "Projected cutoff (mia. DKK)",
            (
                f"{result['projected_cutoff_turnover'] / 1e9:.3f}"
            ),
        )

        f4.metric(
            "Cutoff margin (mio. DKK)",
            (
                f"{result['projected_margin'] / 1e6:,.1f}"
            ),
        )

        df = result["table"].copy()

        st.subheader(
            "Arkiveret Top-35 beregning"
        )

        df = df.sort_values(
            "projected_liquidity_rank"
        )

        display = pd.DataFrame({

            "Projected rank":
                df["projected_liquidity_rank"],

            "Ticker":
                df["ticker"],

            "Selskab":
                df["company"],

            "Status":
                df["prediction_status"],

            "Turnover (mia. DKK)":
                df["accumulated_turnover"] / 1e9,

            "Projected turnover (mia. DKK)":
                df["projected_total_turnover"] / 1e9,

            "Run-rate (mio./dag)":
                df["avg_daily_turnover"] / 1e6,

            "Krævet run-rate (mio./dag)":
                df["required_future_avg"] / 1e6,

        })

        st.dataframe(
            display,
            hide_index=True,
            use_container_width=True,
            height=800,
            column_config={
                "Turnover (mia. DKK)":
                    st.column_config.NumberColumn(
                        format="%.3f"
                    ),

                "Projected turnover (mia. DKK)":
                    st.column_config.NumberColumn(
                        format="%.3f"
                    ),

                "Run-rate (mio./dag)":
                    st.column_config.NumberColumn(
                        format="%.1f"
                    ),

                "Krævet run-rate (mio./dag)":
                    st.column_config.NumberColumn(
                        format="%.1f"
                    ),
            },
        )

        st.subheader(
            "Arkiverede dataadvarsler"
        )

        for warning in result.get(
            "warnings", []
        ):
            st.warning(warning)

        if not result.get("warnings"):
            st.info(
                "Ingen arkiverede dataadvarsler."
            )

    # =====================================================
    # FORECAST DEVELOPMENT
    # =====================================================

    with trend_tab:

        forecast_snapshots = snapshots[
            snapshots["calculation_mode"]
            == "forecast"
        ].copy()

        if forecast_snapshots.empty:

            st.info(
                "Der findes ingen originale "
                "prognoser for denne periode. "
                "Historiske rekonstruktioner indgår "
                "ikke i prognoseudviklingen."
            )

            return

        # Use the latest archived forecast for
        # each market-data date.

        forecast_snapshots = (
            forecast_snapshots
            .sort_values("created_at")
            .drop_duplicates(
                "market_cutoff",
                keep="last",
            )
            .sort_values("market_cutoff")
        )

        history_rows = []

        for _, snapshot in (
            forecast_snapshots.iterrows()
        ):

            archived = load_snapshot(
                snapshot["snapshot_id"]
            )

            table = archived["table"]

            for _, row in table.iterrows():

                history_rows.append({

                    "date": pd.Timestamp(
                        archived["market_cutoff"]
                    ),

                    "ticker":
                        row["ticker"],

                    "projected_rank":
                        row["projected_liquidity_rank"],

                    "projected_turnover_bn":
                        row["projected_total_turnover"]
                        / 1e9,

                    "required_run_rate_m":
                        row["required_future_avg"]
                        / 1e6,

                    "cutoff_turnover_bn":
                        archived["projected_cutoff_turnover"]
                        / 1e9,

                    "status":
                        row["prediction_status"],

                })

        history = pd.DataFrame(history_rows)

        if history.empty:

            st.info(
                "Ingen aktiedata i prognosearkivet."
            )

            return

        available_tickers = sorted(
            history["ticker"].unique()
        )

        default_index = (
            available_tickers.index("BAVA")
            if "BAVA" in available_tickers
            else 0
        )

        ticker = st.selectbox(
            "Vælg aktie",
            available_tickers,
            index=default_index,
            key=f"archive_ticker_{period_id}",
        )

        selected = history[
            history["ticker"] == ticker
        ].sort_values("date").copy()

        st.caption(
            f"{len(selected)} arkiverede handelsdatoer "
            f"for {ticker}."
        )

        if len(selected) < 2:

            st.info(
                "Der kræves mindst to arkiverede "
                "handelsdatoer for at vise udviklingen "
                "som en kurve."
            )

        else:

            st.subheader(
                "Forventet likviditetsplacering"
            )

            rank_chart = selected.set_index(
                "date"
            )[["projected_rank"]].copy()

            rank_chart["Top-25 grænse"] = 25

            st.line_chart(rank_chart)

            st.caption(
                "En lavere numerisk placering er bedre."
            )

            st.subheader(
                "Forventet omsætning og cutoff"
            )

            turnover_chart = selected.set_index(
                "date"
            )[
                [
                    "projected_turnover_bn",
                    "cutoff_turnover_bn",
                ]
            ]

            st.line_chart(turnover_chart)

            st.subheader(
                "Krævet fremtidig run-rate"
            )

            st.line_chart(
                selected.set_index("date")[
                    ["required_run_rate_m"]
                ]
            )

        st.subheader(
            "Historiske prognoseværdier"
        )

        st.dataframe(
            selected,
            hide_index=True,
            use_container_width=True,
        )