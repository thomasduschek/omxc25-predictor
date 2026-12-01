
from datetime import date, timedelta


def get_c25_members(con, as_of):
    """
    Return C25 members on a specific date.

    Membership end dates are inclusive.
    """

    rows = con.execute(
        """
        SELECT DISTINCT ticker
        FROM c25_membership_history
        WHERE valid_from <= ?
          AND (
              valid_to IS NULL
              OR valid_to >= ?
          )
        ORDER BY ticker
        """,
        [as_of, as_of],
    ).fetchall()

    return {row[0] for row in rows}


def get_membership_context(con, period, as_of=None):
    """
    Return the relevant membership context for
    an active or completed index review.
    """

    as_of = as_of or date.today()

    completed = period.effective_date <= as_of

    if completed:
        baseline_date = (
            period.effective_date - timedelta(days=1)
        )
    else:
        baseline_date = as_of

    baseline_members = get_c25_members(
        con,
        baseline_date,
    )

    actual_members = None
    actual_entrants = None
    actual_exits = None

    if completed:
        actual_members = get_c25_members(
            con,
            period.effective_date,
        )

        actual_entrants = (
            actual_members - baseline_members
        )

        actual_exits = (
            baseline_members - actual_members
        )

    return {
        "baseline_date": baseline_date,
        "baseline_members": baseline_members,
        "actual_members": actual_members,
        "actual_entrants": actual_entrants,
        "actual_exits": actual_exits,
        "review_completed": completed,
    }