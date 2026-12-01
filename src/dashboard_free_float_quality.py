"""
Streamlit presentation of free-float data quality.
"""

import pandas as pd
import streamlit as st


def render_free_float_quality(quality):

    if not quality:
        return

    if not quality.get("available", False):

        st.caption(
            "Detaljerede oplysninger om free-float-"
            "datakvalitet er ikke tilgængelige."
        )

        return

    with st.expander(
        "Free float og datakvalitet",
        expanded=False,
    ):

        st.caption(
            "Markedsværdierne kan være nyberegnede, "
            "selv om de underliggende aktiekapital- "
            "og free-float-oplysninger er ældre."
        )

        c1, c2, c3, c4 = st.columns(4)

        c1.metric(
            "Aktier i snapshot",
            quality["securities"],
        )

        c2.metric(
            "Top-35",
            quality["top35"],
        )

        c3.metric(
            "Genanvendte faktorer",
            quality["carried_forward"],
        )

        c4.metric(
            "Ejerkonflikter",
            len(quality["ownership_conflicts"]),
        )

        def format_date(value):

            if value is None:
                return "Ukendt"

            return pd.Timestamp(
                value
            ).strftime("%d-%m-%Y")

        rows = []

        for label, key, threshold in [
            ("Lukkekurser", "price", 1),
            ("Nasdaq-aktieantal", "share_count", 14),
            ("Free-float-faktorer", "free_float", 30),
        ]:

            stats = quality[key]

            age = stats["max_age_days"]

            if age is None:
                status = "Ukendt"

            elif age < 0:
                status = "Fejl"

            elif age >= 90:
                status = "Kritisk"

            elif age >= threshold:
                status = "Ældre data"

            else:
                status = "Aktuel"

            rows.append({
                "Datakilde": label,
                "Ældste kildedato": format_date(
                    stats["oldest_date"]
                ),
                "Nyeste kildedato": format_date(
                    stats["newest_date"]
                ),
                "Maks. alder (dage)": age,
                "Manglende datoer": stats[
                    "missing_dates"
                ],
                "Status": status,
            })

        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            use_container_width=True,
        )

        st.markdown("**Free-float-kildernes kvalitet**")

        quality_rows = [
            {
                "Kvalitetsstatus": key,
                "Antal aktier": value,
            }
            for key, value in
            quality["source_quality"].items()
        ]

        st.dataframe(
            pd.DataFrame(quality_rows),
            hide_index=True,
            use_container_width=True,
        )

        st.caption(
            "OK er en teknisk kvalitetsstatus og "
            "betyder ikke nødvendigvis, at faktoren "
            "er verificeret efter Nasdaqs metode."
        )

        if quality["stale_prices"]:

            st.warning(
                "Aktier med ældre lukkekurser: "
                + ", ".join(
                    quality["stale_prices"]
                )
            )

        if quality["ownership_conflicts"]:

            st.warning(
                "Uafklarede ejerklassifikationer: "
                + ", ".join(
                    quality["ownership_conflicts"]
                )
            )

        if quality["carried_forward"]:

            st.info(
                "Free-float-faktorer genanvendes "
                "fra tidligere observationer. "
                "Daglig genberegning af markedsværdi "
                "er ikke ensbetydende med opdatering "
                "af free-float-faktorerne."
            )
