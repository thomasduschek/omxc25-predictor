
import pandas as pd
import streamlit as st


def format_tickers(tickers):
    if not tickers:
        return "Ingen"

    return ", ".join(sorted(tickers))


def render_historical_analysis(result):

    mode = result.get("calculation_mode")

    if mode not in (
        "reconstruction",
        "turnover_only",
    ):
        return

    st.divider()

    st.header("Historisk indeksrevision")

    actual_members = result.get("actual_members")
    actual_entrants = result.get("actual_entrants")
    actual_exits = result.get("actual_exits")

    if actual_members is None:
        st.info(
            "Indeksrevisionen er endnu ikke "
            "registreret som gennemført."
        )
        return

    actual_members = set(actual_members)
    actual_entrants = set(actual_entrants or [])
    actual_exits = set(actual_exits or [])

    # -------------------------------------------------
    # ACTUAL INDEX CHANGES
    # -------------------------------------------------

    st.subheader("Faktiske indeksændringer")

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Nye medlemmer",
        len(actual_entrants),
    )

    c2.metric(
        "Udtrædende medlemmer",
        len(actual_exits),
    )

    c3.metric(
        "C25-medlemmer efter revision",
        len(actual_members),
    )

    col_in, col_out = st.columns(2)

    with col_in:
        st.markdown("**Optaget**")

        if actual_entrants:
            for ticker in sorted(actual_entrants):
                st.success(ticker)
        else:
            st.info("Ingen nye medlemmer.")

    with col_out:
        st.markdown("**Udtrådt**")

        if actual_exits:
            for ticker in sorted(actual_exits):
                st.error(ticker)
        else:
            st.info("Ingen udtrædelser.")

    # -------------------------------------------------
    # TURNOVER-ONLY PERIODS
    # -------------------------------------------------

    if mode == "turnover_only":

        st.info(
            "Historiske free-float-data er ikke "
            "tilgængelige. En fuld C25-modelberegning "
            "kan derfor ikke foretages."
        )

        return

    # -------------------------------------------------
    # HISTORICAL RECONSTRUCTION
    # -------------------------------------------------

    st.subheader("Modelvalidering")

    df = result["table"].copy()

    predicted_members = set(
        df.loc[
            df["projected_liquidity_rank"] <= 25,
            "ticker",
        ]
    )

    baseline_members = set(
        result["baseline_members"]
    )

    predicted_entrants = (
        predicted_members - baseline_members
    )

    predicted_exits = (
        baseline_members - predicted_members
    )

    correct_members = (
        predicted_members & actual_members
    )

    correct_entrants = (
        predicted_entrants & actual_entrants
    )

    correct_exits = (
        predicted_exits & actual_exits
    )

    false_entrants = (
        predicted_entrants - actual_entrants
    )

    missed_entrants = (
        actual_entrants - predicted_entrants
    )

    false_exits = (
        predicted_exits - actual_exits
    )

    missed_exits = (
        actual_exits - predicted_exits
    )

    # -------------------------------------------------
    # VALIDATION METRICS
    # -------------------------------------------------

    m1, m2, m3 = st.columns(3)

    m1.metric(
        "Korrekte C25-medlemmer",
        f"{len(correct_members)}"
        f" / {len(actual_members)}",
    )

    m2.metric(
        "Korrekte entrants",
        f"{len(correct_entrants)}"
        f" / {len(actual_entrants)}",
    )

    m3.metric(
        "Korrekte exits",
        f"{len(correct_exits)}"
        f" / {len(actual_exits)}",
    )

    exact_match = (
        predicted_members == actual_members
    )

    if exact_match:
        st.success(
            "Modellens beregnede C25-sammensætning "
            "matcher den registrerede faktiske revision."
        )

    else:
        st.warning(
            "Modellens beregnede C25-sammensætning "
            "afviger fra den registrerede revision."
        )

    comparison = pd.DataFrame([
        {
            "Ændring": "Entrants",
            "Predictor": format_tickers(
                predicted_entrants
            ),
            "Nasdaq": format_tickers(
                actual_entrants
            ),
            "Match": (
                predicted_entrants
                == actual_entrants
            ),
        },
        {
            "Ændring": "Exits",
            "Predictor": format_tickers(
                predicted_exits
            ),
            "Nasdaq": format_tickers(
                actual_exits
            ),
            "Match": (
                predicted_exits
                == actual_exits
            ),
        },
    ])

    st.dataframe(
        comparison,
        hide_index=True,
        use_container_width=True,
        column_config={
            "Match": st.column_config.CheckboxColumn(
                "Match"
            ),
        },
    )

    with st.expander("Afvigelser i modelberegningen"):

        st.write(
            "Fejlagtigt forventede entrants:",
            format_tickers(false_entrants),
        )

        st.write(
            "Oversete entrants:",
            format_tickers(missed_entrants),
        )

        st.write(
            "Fejlagtigt forventede exits:",
            format_tickers(false_exits),
        )

        st.write(
            "Oversete exits:",
            format_tickers(missed_exits),
        )

    # -------------------------------------------------
    # HISTORICAL TOP-35 RANKING
    # -------------------------------------------------

    st.subheader("Historisk Top-35 modelberegning")

    ranking = df.sort_values(
        "projected_liquidity_rank"
    ).copy()

    ranking["predicted_c25"] = (
        ranking["ticker"].isin(
            predicted_members
        )
    )

    ranking["actual_c25"] = (
        ranking["ticker"].isin(
            actual_members
        )
    )

    ranking["match"] = (
        ranking["predicted_c25"]
        == ranking["actual_c25"]
    )

    display = pd.DataFrame({
        "Liquidity rank":
            ranking["projected_liquidity_rank"],

        "Ticker":
            ranking["ticker"],

        "Selskab":
            ranking["company"],

        "FF rank":
            ranking["ff_market_cap_rank"],

        "Turnover (mia. DKK)":
            ranking["accumulated_turnover"] / 1e9,

        "C25 før revision":
            ranking["ticker"].isin(baseline_members),

        "Beregnet C25":
            ranking["predicted_c25"],

        "Faktisk C25":
            ranking["actual_c25"],

        "Match":
            ranking["match"],
    })

    st.dataframe(
        display,
        hide_index=True,
        use_container_width=True,
        height=850,
        column_config={
            "Turnover (mia. DKK)":
                st.column_config.NumberColumn(
                    format="%.3f"
                ),
        },
    )

    outside_model = (
        actual_members - set(df["ticker"])
    )

    if outside_model:
        st.warning(
            "Faktiske C25-medlemmer uden for "
            "modellens Top-35: "
            + format_tickers(outside_model)
        )

    st.caption(
        "Resultatet er en historisk rekonstruktion "
        "baseret på tilgængelige data. Det er ikke "
        "en original prognose arkiveret før revisionen."
    )