"""
Simple Nail Salon Decision Engine - V1

This script:
1) Loads appointments, staff shifts, and customers from CSV.
2) Generates:
   - Unprofitable hour recommendations (revenue vs labor).
   - At-risk customer list (overdue vs their usual pattern).

Assumes:
- data/appointments.csv
- data/staff_shifts.csv
- data/customers.csv (optional but supported)
- data/services.csv
You can run:
    python decision_engine.py
"""

import pandas as pd
from datetime import timedelta
from pathlib import Path


DATA_DIR = Path("data")


def load_appointments(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["start_datetime"] = pd.to_datetime(df["start_datetime"])
    df["end_datetime"] = pd.to_datetime(df["end_datetime"])
    # Derive helpers
    df["date"] = df["start_datetime"].dt.date
    df["day_of_week"] = df["start_datetime"].dt.day_name()
    df["hour"] = df["start_datetime"].dt.hour
    return df


def load_staff_shifts(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    # Combine date + times into datetimes for easier handling
    df["date"] = pd.to_datetime(df["date"]).dt.date
    # Convert to datetime using an arbitrary date anchor for time math
    df["start_dt"] = pd.to_datetime(df["date"].astype(str) + " " + df["start_time"])
    df["end_dt"] = pd.to_datetime(df["date"].astype(str) + " " + df["end_time"])
    # Duration in hours
    df["hours"] = (df["end_dt"] - df["start_dt"]).dt.total_seconds() / 3600.0
    return df


def load_customers(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "first_visit_date" in df.columns:
        df["first_visit_date"] = pd.to_datetime(df["first_visit_date"])
    return df


def expand_shifts_to_hours(shifts: pd.DataFrame) -> pd.DataFrame:
    """
    Expand each shift into per-hour rows so we can sum labor cost per hour.

    Output columns: location_id, date, day_of_week, hour, labor_cost
    """
    rows = []
    for _, row in shifts.iterrows():
        current = row["start_dt"]
        while current < row["end_dt"]:
            hour_start = current.replace(minute=0, second=0, microsecond=0)
            # Only full hours; if you want partial hours, refine this.
            labor_cost = row["hourly_rate"]
            rows.append(
                {
                    "location_id": row["location_id"],
                    "date": hour_start.date(),
                    "day_of_week": hour_start.day_name(),
                    "hour": hour_start.hour,
                    "labor_cost": labor_cost,
                }
            )
            current = current + timedelta(hours=1)

    if not rows:
        return pd.DataFrame(
            columns=[
                "location_id",
                "date",
                "day_of_week",
                "hour",
                "labor_cost",
            ]
        )

    df_hours = pd.DataFrame(rows)
    # Multiple staff in same hour => sum costs
    df_hours = (
        df_hours.groupby(
            ["location_id", "date", "day_of_week", "hour"], as_index=False
        )["labor_cost"]
        .sum()
    )
    return df_hours


def recommend_unprofitable_hours(
    appointments: pd.DataFrame,
    shifts: pd.DataFrame,
    min_weeks: int = 4,
    loss_threshold: float = -10.0,
):
    """
    Identify day/hour slots where average profit per hour is negative
    over the last `min_weeks`.

    Returns a list of dict recommendations:
      { 'location_id', 'day_of_week', 'hour', 'avg_revenue', 'avg_labor', 'avg_profit' }
    """
    if appointments.empty or shifts.empty:
        return []

    # Revenue per location/date/hour
    revenue_hourly = (
        appointments[appointments["status"] == "completed"]
        .groupby(["location_id", "date", "day_of_week", "hour"], as_index=False)["price"]
        .sum()
        .rename(columns={"price": "revenue"})
    )

    labor_hourly = expand_shifts_to_hours(shifts)

    # Merge revenue and labor
    merged = revenue_hourly.merge(
        labor_hourly,
        on=["location_id", "date", "day_of_week", "hour"],
        how="left",
    )
    merged["labor_cost"] = merged["labor_cost"].fillna(0.0)
    merged["profit"] = merged["revenue"] - merged["labor_cost"]

    # Require at least `min_weeks` worth of data for a slot
    # First derive "week" from date
    merged["date"] = pd.to_datetime(merged["date"])
    merged["year_week"] = merged["date"].dt.strftime("%Y-%U")

    # Average per weekday/hour across weeks
    weekly_summary = (
        merged.groupby(
            ["location_id", "day_of_week", "hour"], as_index=False
        )
        .agg(
            avg_revenue=("revenue", "mean"),
            avg_labor=("labor_cost", "mean"),
            avg_profit=("profit", "mean"),
            weeks_observed=("year_week", "nunique"),
        )
    )

    # Filter: enough weeks + consistent loss
    mask = (weekly_summary["weeks_observed"] >= min_weeks) & (
        weekly_summary["avg_profit"] <= loss_threshold
    )
    losers = weekly_summary[mask].copy()

    # Turn into human-readable recommendations
    recs = []
    for _, r in losers.iterrows():
        recs.append(
            {
                "location_id": int(r["location_id"]),
                "day_of_week": r["day_of_week"],
                "hour": int(r["hour"]),
                "avg_revenue": round(float(r["avg_revenue"]), 2),
                "avg_labor": round(float(r["avg_labor"]), 2),
                "avg_profit": round(float(r["avg_profit"]), 2),
                "message": (
                    f"Consider cutting one staff member on {r['day_of_week']} at "
                    f"{int(r['hour']):02d}:00. "
                    f"Average revenue ${r['avg_revenue']:.2f} vs labor ${r['avg_labor']:.2f} "
                    f"→ loss of ${r['avg_profit']:.2f} per hour."
                ),
            }
        )
    return recs
def load_services(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    return df

def recommend_at_risk_customers(
    appointments: pd.DataFrame,
    min_visits_for_pattern: int = 3,
    overdue_multiplier: float = 1.5,
    max_days_cap: int = 90,
):
    """
    Identify 'at-risk' customers based on their usual visit pattern and
    estimate the revenue at risk in the next `max_days_cap` days.

    For each customer with >= min_visits_for_pattern completed visits:
      - Compute median interval between visits (days).
      - If days_since_last > median_interval * overdue_multiplier
        AND days_since_last <= max_days_cap -> mark as at-risk.
      - Estimate their value over the next max_days_cap days using:
          avg_ticket * (max_days_cap / median_interval)

    Returns list of dicts:
      {
        'customer_id',
        'last_visit',
        'days_since_last',
        'median_interval_days',
        'avg_ticket',
        'estimated_90d_value',
        'message'
      }
    """
    df = appointments[appointments["status"] == "completed"].copy()
    if df.empty:
        return []

    df["date"] = df["start_datetime"].dt.date
    today = df["date"].max()

    recs = []

    for customer_id, group in df.groupby("customer_id"):
        group = group.sort_values("date")
        if len(group) < min_visits_for_pattern:
            continue

        dates = group["date"].drop_duplicates().tolist()
        if len(dates) < min_visits_for_pattern:
            continue

        intervals = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
        if not intervals:
            continue

        median_interval = pd.Series(intervals).median()
        last_visit = dates[-1]
        days_since_last = (today - last_visit).days

        if days_since_last > median_interval * overdue_multiplier and days_since_last <= max_days_cap:
            total_spend = group["price"].sum()
            visit_count = len(group)
            avg_ticket = total_spend / visit_count if visit_count > 0 else 0.0

            expected_visits_90d = max_days_cap / median_interval if median_interval > 0 else 0.0
            expected_visit_90d = min(expected_visits_90d, 6)
            est_90d_value = avg_ticket * expected_visits_90d

            recs.append(
                {
                    "customer_id": customer_id,
                    "last_visit": str(last_visit),
                    "days_since_last": int(days_since_last),
                    "median_interval_days": float(median_interval),
                    "avg_ticket": round(avg_ticket, 2),
                    "estimated_90d_value": round(est_90d_value, 2),
                    "message": (
                        f"Customer {customer_id} is overdue by "
                        f"{days_since_last - median_interval:.0f} days vs their usual "
                        f"~{median_interval:.0f}-day pattern. "
                        f"Est. next-90-day value ≈ ${est_90d_value:.0f} if retained."
                    ),
                }
            )

    return recs
def recommend_price_increase_services(
    appointments: pd.DataFrame,
    services: pd.DataFrame | None = None,
    min_completed: int = 5,
    top_n: int = 3,
):
    """
    Flag high-volume, high-revenue services as candidates for a small test
    price increase.

    Heuristic:
    - Only completed appointments.
    - Aggregate by service.
    - Keep services with at least `min_completed` appts in the window.
    - Sort by total revenue descending.
    - Return top `top_n`.

    If a services table is provided, uses service_name; otherwise falls
    back to service_id.
    """
    df = appointments[appointments["status"] == "completed"].copy()
    if df.empty:
        return []

    # Attach service_name if we have a services table
    if services is not None and "service_id" in df.columns:
        svc_lookup = services[["service_id", "service_name"]].drop_duplicates()
        df = df.merge(svc_lookup, on="service_id", how="left")

    # pick identifier
    if "service_name" in df.columns:
        svc_col = "service_name"
    elif "service_id" in df.columns:
        svc_col = "service_id"
    else:
        return []

    total_completed = len(df)

    agg = (
        df.groupby(svc_col, as_index=False)
        .agg(
            completed=("price", "count"),
            total_revenue=("price", "sum"),
            avg_price=("price", "mean"),
        )
    )

    agg = agg[agg["completed"] >= min_completed]
    if agg.empty:
        return []

    agg["share_of_appts"] = agg["completed"] / total_completed
    agg = agg.sort_values("total_revenue", ascending=False).head(top_n)

    recs = []
    for _, r in agg.iterrows():
        name = r[svc_col]
        recs.append(
            {
                "service": name,
                "completed": int(r["completed"]),
                "total_revenue": float(r["total_revenue"]),
                "avg_price": float(r["avg_price"]),
                "share_of_appts": float(r["share_of_appts"]),
                "message": (
                    f"Consider testing a small price increase on '{name}'. "
                    f"It accounted for {r['completed']} completed appointments "
                    f"({r['share_of_appts']*100:.1f}% of this period) "
                    f"with an average ticket of ${r['avg_price']:.2f}."
                ),
            }
        )
    return recs


def main():
    # --- Load data ---
    appt_path = DATA_DIR / "appointments.csv"
    shifts_path = DATA_DIR / "staff_shifts.csv"
    customers_path = DATA_DIR / "customers.csv"
    services_path = DATA_DIR / "services.csv"

    if not appt_path.exists():
        raise FileNotFoundError(f"Missing {appt_path}. Put your appointments export there.")
    if not shifts_path.exists():
        raise FileNotFoundError(f"Missing {shifts_path}. Put your staff_shifts export there.")

    appointments = load_appointments(appt_path)
    # Focus on the most recent 7 days in the data
    latest_date = appointments["start_datetime"].dt.date.max()
    cutoff = latest_date - pd.Timedelta(days=6)
    appointments = appointments[appointments["start_datetime"].dt.date.between(cutoff, latest_date)]
    shifts = load_staff_shifts(shifts_path)

    # print_basic_summary(appointments, shifts)

    services = None
    if services_path.exists():
        services = load_services(services_path)


    # customers optional
    customers = None
    if customers_path.exists():
        customers = load_customers(customers_path)

    # --- Generate recommendations ---
    # Looser settings for exploration:
    unprofitable = recommend_unprofitable_hours(
        appointments,
        shifts,
        min_weeks=3,  # requires 3 weeks
        loss_threshold=-2.0  # any slot losing $2/hr on average
    )
    mode = "strict"

    # if nothing found, fall back to a looser "watchlist" view
    if not unprofitable:
        unprofitable = recommend_unprofitable_hours(
            appointments,
            shifts,
            min_weeks=1,
            loss_threshold=-0.01,  # basically <= $0 profit
        )
        mode = "watchlist"

    # Estimated total loss per week from the flagged hours
    total_loss_per_week = -sum(
        rec["avg_profit"] for rec in unprofitable if rec["avg_profit"] < 0
    )

    estimated_loss_per_month = total_loss_per_week * 4  # rough month
    estimated_loss_per_year = total_loss_per_week * 52

    at_risk = recommend_at_risk_customers(
        appointments,
        min_visits_for_pattern=2,  # allow pattern with 2+ visits
        overdue_multiplier=1.5,  # 50% later than normal
        max_days_cap=90,
    )
    total_90d_risk = sum(rec["estimated_90d_value"] for rec in at_risk)

    price_candidates = recommend_price_increase_services(
        appointments,
        services,
        min_completed=5,
        top_n=3,
    )

    # --- Print "Decision Brief" style output ---
    print("=" * 70)
    print("WEEKLY DECISION BRIEF")
    print("=" * 70)

    # Top-level TL;DR from these two signals
    print("\nTop Recommendations:")
    if unprofitable:
        # pick the worst (most negative) hour
        top = sorted(unprofitable, key=lambda r: r["avg_profit"])[0]
        label = "unprofitable" if mode == "strict" else "low-margin"
        print(f"1) {top['message']} (flagged as {label} hour).")
        if total_loss_per_week > 0:
            print(
                f"   These flagged hours together are losing about "
                f"${total_loss_per_week:.2f} per week."
            )
    else:
        print("1) No clearly unprofitable or low-margin hours detected.")

    if at_risk:
        print(
            f"2) {len(at_risk)} regular customers are overdue; "
            f"estimated next-90-day revenue at risk ≈ ${total_90d_risk:.0f}."
        )
    else:
        print("2) No at-risk customers detected (given current rules).")

    if price_candidates:
        print(f"3) {price_candidates[0]['message']}")
    else:
        print("3) No clear price test candidates (need more volume or service data).")

    # Detailed sections
    header = "--- Unprofitable Hours (worst 5) ---" if mode == "strict" \
        else "--- Low-margin Hours (watchlist, worst 5) ---"
    print(f"\n{header}")
    if not unprofitable:
        print("None flagged.")
    else:
        unprofitable_sorted = sorted(unprofitable, key=lambda r: r["avg_profit"])
        for rec in unprofitable_sorted[:5]:
            print(f"- {rec['message']}")

        print(
            f"\nEstimated total loss from these flagged hours: "
            f"${total_loss_per_week:.2f} per week (on average)."
        )
        print(
            f"≈ ${estimated_loss_per_month:.0f} per month, or about "
            f"${estimated_loss_per_year:.0f} per year."
        )
    print("\n--- At-Risk Customers (sample up to 10) ---")
    if not at_risk:
        print("None flagged.")
    else:
        print(
            f"Total estimated next-90-day revenue at risk: "
            f"${total_90d_risk:.0f} across {len(at_risk)} customers."
        )
        for rec in at_risk[:10]:
            print(
                f"- {rec['message']} "
                f"(Avg ticket: ${rec['avg_ticket']:.2f})"
            )

    # Build a machine-friendly recommendations payload
    recommendations = {
        "summary": {
            "total_revenue": float(
                appointments[appointments["status"] == "completed"]["price"].sum()
            ),
            "completed_appointments": int(
                (appointments["status"] == "completed").sum()
            ),
        },
        "unprofitable_hours": unprofitable,
        "price_test_services": price_candidates,
        "at_risk_customers": at_risk,
    }

    # Write to JSON for other tools to consume
    import json
    from pathlib import Path
    out_path = Path("recommendations.json")
    with out_path.open("w") as f:
        json.dump(recommendations, f, indent=2)
    print(f"\n[INFO] Wrote structured output to {out_path}")
    print("\nDone.")

    print("\n--- Strong Services (price test candidates) ---")
    if not price_candidates:
        print("None flagged.")
    else:
        for rec in price_candidates:
            print(f"- {rec['message']}")
if __name__ == "__main__":

    def print_basic_summary(appointments: pd.DataFrame, shifts: pd.DataFrame) -> None:
        completed = appointments[appointments["status"] == "completed"].copy()
        if completed.empty:
            print("\n[SUMMARY] No completed appointments in data.")
            return

        total_revenue = completed["price"].sum()
        total_appts = len(completed)
        start = completed["start_datetime"].min()
        end = completed["start_datetime"].max()

        num_customers = completed["customer_id"].nunique()
        num_staff = completed["staff_id"].nunique()
        num_locations = completed["location_id"].nunique()

        print("\n[SUMMARY] Data window:")
        print(f"  From {start.date()} to {end.date()}")
        print(f"  Completed appointments: {total_appts}")
        print(f"  Total revenue: ${total_revenue:,.2f}")
        print(f"  Unique customers: {num_customers}")
        print(f"  Staff: {num_staff}, Locations: {num_locations}")

        def recommend_price_increase_services(
                appointments: pd.DataFrame,
                min_completed: int = 5,
                top_n: int = 3,
        ):
            """
            Flag high-volume, high-revenue services as candidates for a small test
            price increase.

            Heuristic:
            - Only completed appointments.
            - Aggregate by service.
            - Keep services with at least `min_completed` appts in the window.
            - Sort by total revenue descending.
            - Return top `top_n`.

            Uses 'service_name' if available, otherwise 'service_id'.
            """
            df = appointments[appointments["status"] == "completed"].copy()
            if df.empty:
                return []

            # pick identifier
            if "service_name" in df.columns:
                svc_col = "service_name"
            elif "service_id" in df.columns:
                svc_col = "service_id"
            else:
                # nothing to group by
                return []

            total_completed = len(df)

            agg = (
                df.groupby(svc_col, as_index=False)
                .agg(
                    completed=("price", "count"),
                    total_revenue=("price", "sum"),
                    avg_price=("price", "mean"),
                )
            )

            # filter on minimum volume
            agg = agg[agg["completed"] >= min_completed]
            if agg.empty:
                return []

            agg["share_of_appts"] = agg["completed"] / total_completed

            # sort by revenue
            agg = agg.sort_values("total_revenue", ascending=False).head(top_n)

            recs = []
            for _, r in agg.iterrows():
                name = r[svc_col]
                recs.append(
                    {
                        "service": name,
                        "completed": int(r["completed"]),
                        "total_revenue": float(r["total_revenue"]),
                        "avg_price": float(r["avg_price"]),
                        "share_of_appts": float(r["share_of_appts"]),
                        "message": (
                            f"Consider testing a small price increase on '{name}'. "
                            f"It accounted for {r['completed']} completed appointments "
                            f"({r['share_of_appts'] * 100:.1f}% of this period) "
                            f"with an average ticket of ${r['avg_price']:.2f}."
                        ),
                    }
                )
            return recs
    main()

    appointments = load_appointments(DATA_DIR / "appointments.csv")
    shifts = load_staff_shifts(DATA_DIR / "staff_shifts.csv")

    print_basic_summary(appointments, shifts)