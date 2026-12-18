"""
Peak Seasonal Trend Module (Chart 4) — Global-Filter Synchronized Version
London Female Solo Travel Safety Dashboard

Reads directly from london_safety_3nf_final.db (Strict 3NF):
  - Accommodation, Neighborhood, TubeStation (for dynamic Haversine distance -> preserves 3NF)
  - SafetyPriorityWeight, AccommodationSafetyFactor
  - v_neighborhood_map_summary
  - v_latest_facility_evidence
  - v_accommodation_seasonal_trend
  - v_neighborhood_seasonal_trend

Synchronizes with ALL global dashboard filters:
  1. Neighborhood / Borough (from Heatmap click or dropdown)
  2. Neighborhood Safety Score range (0–10)
  3. Budget / Nightly Price range (£ GBP)
  4. Distance to Nearest Tube Station (meters or walking minutes, computed dynamically via Haversine)
  5. Dynamic Top-5 Priority Safety Facilities (weighted average: 30% / 25% / 20% / 15% / 10%)
  6. Facility Safety Score range (0–10)
  7. Property Type (optional) & Specific Shortlisted Listings (up to 5)

Usage 1 — Standalone full-filter interactive Dash preview:
    python seasonal_trend.py

Usage 2 — Plug into team's app.py:
    from seasonal_trend import (
        build_seasonal_section,
        register_seasonal_callbacks,
        filter_accommodations,
        build_seasonal_trend_figure,
    )
"""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Iterable, Optional, Sequence

import pandas as pd
import plotly.graph_objects as go

DEFAULT_DB_PATH = "london_safety_3nf_final.db"

MONTH_LABELS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]

# Cohesive plum-and-botanical muted palette harmonized with dashboard primary (#70449a)
LINE_COLORS = ["#70449a", "#4F9A8A", "#C46D85", "#5B76A8", "#C89B54"]

DEMAND_PROFILE_ORDER = [
    "Summer Peak",
    "Off-Peak Value",
    "Holiday Driven",
    "Business Steady",
]


def _connect(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    if not path.exists() and not path.is_absolute():
        fallback = Path(__file__).resolve().parent / path
        if fallback.exists():
            path = fallback
    if not path.exists():
        raise FileNotFoundError(
            f"Database file not found: {path.resolve()}. "
            "Place london_safety_3nf_final.db in the project root or pass db_path explicitly."
        )
    return sqlite3.connect(str(path))


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between accommodation and nearest Tube station."""
    radius_m = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * radius_m * math.asin(math.sqrt(min(1.0, a)))


def _normalize_borough_selection(
    selected_boroughs: Optional[str | Sequence[str]],
) -> list[str]:
    """Accept None, 'ALL', a single borough string (from map click), or a list of boroughs."""
    if selected_boroughs is None:
        return []
    if isinstance(selected_boroughs, str):
        cleaned = selected_boroughs.strip()
        if not cleaned or cleaned.upper() in {"ALL", "__ALL__", "ALL LONDON", "ALL LONDON BOROUGHS"}:
            return []
        return [cleaned]
    out = [
        str(b).strip()
        for b in selected_boroughs
        if b and str(b).strip().upper() not in {"ALL", "__ALL__", "ALL LONDON", "ALL LONDON BOROUGHS"}
    ]
    return out


# ============================================================
# 1. Metadata & Dynamic Weighted Facility Scoring
# ============================================================
def load_filter_metadata(db_path: str | Path = DEFAULT_DB_PATH) -> dict:
    """Load dropdown options and slider bounds directly from the 3NF database."""
    with _connect(db_path) as conn:
        boroughs = pd.read_sql_query(
            "SELECT name FROM Neighborhood ORDER BY name;", conn
        )["name"].tolist()

        facilities = pd.read_sql_query(
            """
            SELECT factor_id, factor_name, category, default_priority_rank
            FROM AccommodationSafetyFactor
            WHERE factor_type = 'FACILITY'
            ORDER BY COALESCE(default_priority_rank, 99), factor_id;
            """,
            conn,
        )

        weights = pd.read_sql_query(
            "SELECT priority_rank, weight_value, priority_label FROM SafetyPriorityWeight ORDER BY priority_rank;",
            conn,
        )

        price_bounds = conn.execute(
            "SELECT MIN(nightly_price), MAX(nightly_price) FROM Accommodation;"
        ).fetchone()
        if price_bounds is None or price_bounds[0] is None or price_bounds[1] is None:
            min_p, max_p = 50, 300
        else:
            min_p, max_p = math.floor(price_bounds[0]), math.ceil(price_bounds[1])

    default_top5_ids = (
        facilities[facilities["default_priority_rank"].notna()]
        .sort_values("default_priority_rank")["factor_id"]
        .astype(int)
        .tolist()
    )

    return {
        "boroughs": boroughs,
        "facilities_df": facilities,
        "weights_df": weights,
        "default_top5_ids": default_top5_ids,
        "min_price": min_p,
        "max_price": max_p,
    }


def load_accommodations_master(
    db_path: str | Path = DEFAULT_DB_PATH,
    priority_factor_ids: Optional[Sequence[int]] = None,
    unknown_score: Optional[float] = None,
) -> pd.DataFrame:
    """
    Build the unified accommodation master table combining:
      - Borough & Neighborhood Safety Score (v_neighborhood_map_summary)
      - Nightly Price & Property Type & Demand Profile (Accommodation)
      - Nearest Tube Station & dynamically computed Haversine distance / walk time (TubeStation)
      - Dynamically computed Weighted Top-5 Facility Safety Score (v_latest_facility_evidence + SafetyPriorityWeight)

    Parameters
    ----------
    priority_factor_ids : Sequence[int] | None
        Ordered list of 1..5 factor_ids chosen by the user (index 0 = 1st priority, 30%).
        Defaults to the DB's default_priority_rank 1..5.
    unknown_score : float | None
        How to treat UNKNOWN facility evidence:
          - None (default): exclude UNKNOWN from denominator and expose evidence_coverage_pct
          - float (e.g., 4.0): conservative risk score for UNKNOWN (fixed 100% denominator)
    """
    with _connect(db_path) as conn:
        base_df = pd.read_sql_query(
            """
            SELECT
                a.accommodation_id,
                a.listing_name,
                a.property_type,
                a.neighborhood_id,
                n.name AS neighborhood_name,
                a.nightly_price,
                a.demand_profile,
                a.latitude AS acc_lat,
                a.longitude AS acc_lon,
                t.station_name AS nearest_station,
                t.tube_line,
                t.latitude AS st_lat,
                t.longitude AS st_lon,
                m.neighborhood_safety_score
            FROM Accommodation a
            JOIN Neighborhood n ON a.neighborhood_id = n.neighborhood_id
            JOIN TubeStation t ON a.station_id = t.station_id
            JOIN v_neighborhood_map_summary m ON a.neighborhood_id = m.neighborhood_id
            ORDER BY a.accommodation_id;
            """,
            conn,
        )

        ev_df = pd.read_sql_query(
            """
            SELECT accommodation_id, factor_id, default_priority_rank, evidence_score
            FROM v_latest_facility_evidence;
            """,
            conn,
        )

        w_df = pd.read_sql_query(
            "SELECT priority_rank, weight_value FROM SafetyPriorityWeight ORDER BY priority_rank;",
            conn,
        )

    # 1. Dynamic Haversine distance to nearest Tube station (keeps DB in strict 3NF)
    base_df["distance_to_station_m"] = [
        round(_haversine_meters(r.acc_lat, r.acc_lon, r.st_lat, r.st_lon), 0)
        for r in base_df.itertuples()
    ]
    base_df["walk_time_min"] = (base_df["distance_to_station_m"] / 80.0).round(1)

    # 2. Resolve ordered Top-5 priority factor IDs
    if priority_factor_ids:
        top_ids = [int(x) for x in priority_factor_ids][:5]
    else:
        top_ids = (
            ev_df[ev_df["default_priority_rank"].notna()][["factor_id", "default_priority_rank"]]
            .drop_duplicates()
            .sort_values("default_priority_rank")["factor_id"]
            .astype(int)
            .tolist()
        )

    weight_lookup = dict(zip(w_df["priority_rank"].astype(int), w_df["weight_value"].astype(float)))
    raw_weights = {fid: weight_lookup[rank] for rank, fid in enumerate(top_ids, start=1)}
    total_w = sum(raw_weights.values()) if raw_weights else 1.0
    norm_weights = {fid: w / total_w for fid, w in raw_weights.items()}

    sub_ev = ev_df[ev_df["factor_id"].isin(top_ids)].copy()
    sub_ev["weight"] = sub_ev["factor_id"].map(norm_weights)

    if unknown_score is not None:
        sub_ev["eff_score"] = sub_ev["evidence_score"].fillna(float(unknown_score))
        sub_ev["known_w"] = sub_ev["weight"]
    else:
        sub_ev["eff_score"] = sub_ev["evidence_score"]
        sub_ev["known_w"] = sub_ev["weight"].where(sub_ev["eff_score"].notna(), 0.0)

    sub_ev["weighted_pts"] = (sub_ev["eff_score"] * sub_ev["weight"]).fillna(0.0)

    score_agg = (
        sub_ev.groupby("accommodation_id", as_index=False)
        .agg(weighted_pts=("weighted_pts", "sum"), known_w=("known_w", "sum"))
    )
    score_agg["facility_safety_score"] = (
        score_agg["weighted_pts"] / score_agg["known_w"].replace(0, float("nan"))
    ).astype(float).round(2)
    score_agg["evidence_coverage_pct"] = (score_agg["known_w"] * 100.0).round(1)

    master = base_df.merge(
        score_agg[["accommodation_id", "facility_safety_score", "evidence_coverage_pct"]],
        on="accommodation_id",
        how="left",
    )
    return master


def filter_accommodations(
    db_path: str | Path = DEFAULT_DB_PATH,
    selected_boroughs: Optional[str | Sequence[str]] = None,
    area_safety_range: Optional[tuple[float, float]] = None,
    facility_safety_range: Optional[tuple[float, float]] = None,
    budget_range: Optional[tuple[float, float]] = None,
    max_distance_m: Optional[float] = None,
    max_walk_min: Optional[float] = None,
    property_types: Optional[Sequence[str]] = None,
    priority_factor_ids: Optional[Sequence[int]] = None,
    unknown_score: Optional[float] = None,
) -> pd.DataFrame:
    """
    Unified global filter engine shared across charts so Chart 4 always respects
    every active dashboard filter (Neighborhood, Area Safety, Facility Safety,
    Top-5 Priority Factors, Budget, Distance to Tube, Property Type).
    """
    df = load_accommodations_master(
        db_path=db_path,
        priority_factor_ids=priority_factor_ids,
        unknown_score=unknown_score,
    )

    borough_list = _normalize_borough_selection(selected_boroughs)
    if borough_list:
        df = df[df["neighborhood_name"].isin(borough_list)]

    if area_safety_range is not None:
        lo, hi = float(area_safety_range[0]), float(area_safety_range[1])
        df = df[df["neighborhood_safety_score"].between(lo, hi)]

    if facility_safety_range is not None:
        lo, hi = float(facility_safety_range[0]), float(facility_safety_range[1])
        df = df[df["facility_safety_score"].notna() & df["facility_safety_score"].between(lo, hi)]

    if budget_range is not None:
        lo, hi = float(budget_range[0]), float(budget_range[1])
        df = df[df["nightly_price"].between(lo, hi)]

    if max_distance_m is not None:
        df = df[df["distance_to_station_m"] <= float(max_distance_m)]

    if max_walk_min is not None:
        df = df[df["walk_time_min"] <= float(max_walk_min)]

    if property_types:
        df = df[df["property_type"].isin(list(property_types))]

    return df.sort_values(
        ["facility_safety_score", "neighborhood_safety_score", "nightly_price"],
        ascending=[False, False, True],
    ).reset_index(drop=True)


# ============================================================
# 2. Load Filtered Seasonal Trends & Compute Decision Insights
# ============================================================
def load_filtered_seasonal_data(
    db_path: str | Path = DEFAULT_DB_PATH,
    selected_boroughs: Optional[str | Sequence[str]] = None,
    area_safety_range: Optional[tuple[float, float]] = None,
    facility_safety_range: Optional[tuple[float, float]] = None,
    budget_range: Optional[tuple[float, float]] = None,
    max_distance_m: Optional[float] = None,
    max_walk_min: Optional[float] = None,
    property_types: Optional[Sequence[str]] = None,
    priority_factor_ids: Optional[Sequence[int]] = None,
    unknown_score: Optional[float] = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Returns:
      - filtered_meta_df : accommodations passing ALL global filters
      - seasonal_df      : 12-month rows for the filtered accommodations (enriched with safety & distance)
      - cohort_monthly   : monthly avg/min/max rolled up strictly from the filtered cohort
      - market_monthly   : unfiltered borough/London baseline monthly average for comparison
    """
    filtered_meta = filter_accommodations(
        db_path=db_path,
        selected_boroughs=selected_boroughs,
        area_safety_range=area_safety_range,
        facility_safety_range=facility_safety_range,
        budget_range=budget_range,
        max_distance_m=max_distance_m,
        max_walk_min=max_walk_min,
        property_types=property_types,
        priority_factor_ids=priority_factor_ids,
        unknown_score=unknown_score,
    )

    borough_list = _normalize_borough_selection(selected_boroughs)

    with _connect(db_path) as conn:
        # Unfiltered market baseline for the selected borough(s) or all London
        if borough_list:
            placeholders = ",".join("?" for _ in borough_list)
            market_monthly = pd.read_sql_query(
                f"""
                SELECT
                    month,
                    COUNT(DISTINCT accommodation_id) AS listing_count,
                    ROUND(AVG(occupancy_rate_pct), 1) AS avg_occupancy_rate_pct,
                    ROUND(AVG(avg_seasonal_price_gbp), 2) AS avg_seasonal_price_gbp
                FROM v_accommodation_seasonal_trend
                WHERE neighborhood_name IN ({placeholders})
                GROUP BY month
                ORDER BY month;
                """,
                conn,
                params=borough_list,
            )
        else:
            market_monthly = pd.read_sql_query(
                """
                SELECT
                    month,
                    COUNT(DISTINCT accommodation_id) AS listing_count,
                    ROUND(AVG(occupancy_rate_pct), 1) AS avg_occupancy_rate_pct,
                    ROUND(AVG(avg_seasonal_price_gbp), 2) AS avg_seasonal_price_gbp
                FROM v_accommodation_seasonal_trend
                GROUP BY month
                ORDER BY month;
                """,
                conn,
            )

        if filtered_meta.empty:
            return filtered_meta, pd.DataFrame(), pd.DataFrame(), market_monthly

        ids = filtered_meta["accommodation_id"].astype(int).tolist()
        id_placeholders = ",".join("?" for _ in ids)
        seasonal_raw = pd.read_sql_query(
            f"""
            SELECT
                accommodation_id,
                year,
                month,
                occupancy_rate_pct,
                avg_seasonal_price_gbp,
                season_tier
            FROM v_accommodation_seasonal_trend
            WHERE accommodation_id IN ({id_placeholders})
            ORDER BY accommodation_id, month;
            """,
            conn,
            params=ids,
        )

    seasonal_df = seasonal_raw.merge(filtered_meta, on="accommodation_id", how="inner")

    cohort_monthly = (
        seasonal_df.groupby("month", as_index=False)
        .agg(
            listing_count=("accommodation_id", "nunique"),
            avg_occupancy_rate_pct=("occupancy_rate_pct", "mean"),
            min_occupancy_rate_pct=("occupancy_rate_pct", "min"),
            max_occupancy_rate_pct=("occupancy_rate_pct", "max"),
            avg_seasonal_price_gbp=("avg_seasonal_price_gbp", "mean"),
            min_seasonal_price_gbp=("avg_seasonal_price_gbp", "min"),
            max_seasonal_price_gbp=("avg_seasonal_price_gbp", "max"),
        )
        .sort_values("month")
    )
    cohort_monthly["avg_occupancy_rate_pct"] = cohort_monthly["avg_occupancy_rate_pct"].round(1)
    cohort_monthly["avg_seasonal_price_gbp"] = cohort_monthly["avg_seasonal_price_gbp"].round(2)

    return filtered_meta, seasonal_df, cohort_monthly, market_monthly


def pick_default_representative_listings(
    filtered_meta_df: pd.DataFrame,
    max_listings: int = 3,
) -> list[str]:
    """
    Pick the Top 3 highest-safety matching stays (same priority ranking as the
    Matching Accommodation Listing table: facility safety desc, neighborhood safety desc, price asc).
    """
    if filtered_meta_df.empty:
        return []
    return filtered_meta_df["listing_name"].head(max_listings).tolist()


def compute_seasonal_insights(
    filtered_meta_df: pd.DataFrame,
    seasonal_df: pd.DataFrame,
    cohort_monthly: pd.DataFrame,
    metric: str = "occupancy",
) -> dict[str, str]:
    """Generate metric-consistent booking KPIs (pure occupancy OR pure price)."""
    is_price = (metric == "price")
    if is_price:
        labels = {
            "peak_label": "Highest Price Month",
            "low_label": "Lowest Price Month",
            "swing_label": "Seasonal Price Swing",
        }
    else:
        labels = {
            "peak_label": "Peak Occupancy Month",
            "low_label": "Quietest Month",
            "swing_label": "Seasonal Occupancy Swing",
        }

    n_matched = len(filtered_meta_df)
    if n_matched == 0 or seasonal_df.empty or cohort_monthly.empty:
        return {
            **labels,
            "matched_count_text": "0 stays match current filters",
            "peak_month_text": "No matching stays",
            "offpeak_month_text": "Relax a filter to view trends",
            "swing_text": "—",
        }

    if is_price:
        peak_row = cohort_monthly.loc[cohort_monthly["avg_seasonal_price_gbp"].idxmax()]
        low_row = cohort_monthly.loc[cohort_monthly["avg_seasonal_price_gbp"].idxmin()]
        peak_m = MONTH_LABELS[int(peak_row["month"]) - 1]
        low_m = MONTH_LABELS[int(low_row["month"]) - 1]
        min_p = float(low_row["avg_seasonal_price_gbp"])
        max_p = float(peak_row["avg_seasonal_price_gbp"])
        swing_pct = ((max_p - min_p) / min_p * 100.0) if min_p > 0 else 0.0
        return {
            **labels,
            "matched_count_text": f"{n_matched} matching stay{'s' if n_matched != 1 else ''}",
            "peak_month_text": f"{peak_m} (£{max_p:.0f}/nt avg · up to £{peak_row['max_seasonal_price_gbp']:.0f}/nt)",
            "offpeak_month_text": f"{low_m} (£{min_p:.0f}/nt avg · down to £{low_row['min_seasonal_price_gbp']:.0f}/nt)",
            "swing_text": f"+{swing_pct:.0f}% (£{min_p:.0f} → £{max_p:.0f}/nt)",
        }

    peak_row = cohort_monthly.loc[cohort_monthly["avg_occupancy_rate_pct"].idxmax()]
    low_row = cohort_monthly.loc[cohort_monthly["avg_occupancy_rate_pct"].idxmin()]
    peak_m = MONTH_LABELS[int(peak_row["month"]) - 1]
    low_m = MONTH_LABELS[int(low_row["month"]) - 1]
    min_o = float(low_row["avg_occupancy_rate_pct"])
    max_o = float(peak_row["avg_occupancy_rate_pct"])
    swing_pp = max_o - min_o

    return {
        **labels,
        "matched_count_text": f"{n_matched} matching stay{'s' if n_matched != 1 else ''}",
        "peak_month_text": f"{peak_m} ({max_o:.1f}% avg · up to {peak_row['max_occupancy_rate_pct']:.0f}%)",
        "offpeak_month_text": f"{low_m} ({min_o:.1f}% avg · down to {low_row['min_occupancy_rate_pct']:.0f}%)",
        "swing_text": f"+{swing_pp:.1f} pp ({min_o:.1f}% → {max_o:.1f}%)",
    }


def _format_month_ranges(months: list[int]) -> str:
    """Format sorted 1..12 month ints compactly, e.g. [1,2,3,11] -> 'Jan–Mar & Nov'."""
    if not months:
        return ""
    months = sorted(set(months))
    if len(months) == 12:
        return "all year"
    ranges: list[tuple[int, int]] = []
    start = prev = months[0]
    for m in months[1:]:
        if m == prev + 1:
            prev = m
        else:
            ranges.append((start, prev))
            start = prev = m
    ranges.append((start, prev))
    parts = [
        MONTH_LABELS[a - 1] if a == b else f"{MONTH_LABELS[a - 1]}–{MONTH_LABELS[b - 1]}"
        for a, b in ranges
    ]
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " & " + parts[-1]


def compute_booking_verdict(
    filtered_meta_df: pd.DataFrame,
    seasonal_df: pd.DataFrame,
    cohort_monthly: pd.DataFrame,
    selected_listings: Optional[Sequence[str]] = None,
    metric: str = "occupancy",
    planned_month: Optional[int] = None,
    budget_range: Optional[tuple[float, float]] = None,
) -> str:
    """Generate a concise, metric-consistent one-line booking recommendation."""
    if filtered_meta_df.empty or seasonal_df.empty or cohort_monthly.empty:
        return "No matching stays under current filters — relax a filter to get a booking recommendation."

    valid_names = set(filtered_meta_df["listing_name"].tolist())
    if selected_listings:
        target = [n for n in selected_listings if n in valid_names][:5]
        if not target:
            target = pick_default_representative_listings(filtered_meta_df, max_listings=3)
    else:
        target = pick_default_representative_listings(filtered_meta_df, max_listings=3)

    comp = seasonal_df[seasonal_df["listing_name"].isin(target)].copy()
    if comp.empty:
        return "Select at least one accommodation above to compare seasonal booking recommendations."

    is_price = (metric == "price")
    pm = int(planned_month) if (planned_month and 1 <= int(planned_month) <= 12) else 0
    budget_cap = float(budget_range[1]) if (budget_range is not None and budget_range[1] is not None and budget_range[1] > 0) else None

    if not is_price:
        low_row = cohort_monthly.loc[cohort_monthly["avg_occupancy_rate_pct"].idxmin()]
        peak_row = cohort_monthly.loc[cohort_monthly["avg_occupancy_rate_pct"].idxmax()]
        low_m = MONTH_LABELS[int(low_row["month"]) - 1]
        peak_m_num = int(peak_row["month"])
        peak_m = MONTH_LABELS[peak_m_num - 1]

        if pm:
            m_lbl = MONTH_LABELS[pm - 1]
            sub = comp[comp["month"] == pm].sort_values("occupancy_rate_pct", ascending=True)
            if sub.empty:
                return f"No seasonal records available for {m_lbl}."
            easiest = sub.iloc[0]
            busy = sub[sub["occupancy_rate_pct"] >= 85.0]
            if len(busy) == 0:
                return (
                    f"{m_lbl} trip — Comfortable availability (<85%) across all {len(sub)} compared stays; "
                    f"{easiest['listing_name']} is calmest ({easiest['occupancy_rate_pct']:.1f}% occ)."
                )
            if len(busy) == len(sub):
                return (
                    f"{m_lbl} trip — All {len(sub)} compared stays exceed 85% demand (book early); "
                    f"{easiest['listing_name']} is least crowded ({easiest['occupancy_rate_pct']:.1f}% occ), "
                    f"or shift toward {low_m} ({low_row['avg_occupancy_rate_pct']:.1f}% avg)."
                )
            busiest = busy.sort_values("occupancy_rate_pct", ascending=False).iloc[0]
            return (
                f"{m_lbl} trip — Easiest to book: {easiest['listing_name']} ({easiest['occupancy_rate_pct']:.1f}% occ). "
                f"{busiest['listing_name']} hits {busiest['occupancy_rate_pct']:.1f}% (≥85% — book early)."
            )

        peak_sub = comp[comp["month"] == peak_m_num].sort_values("occupancy_rate_pct", ascending=True)
        calmest_peak = peak_sub.iloc[0]
        return (
            f"Flexible dates — {low_m} is quietest overall ({low_row['avg_occupancy_rate_pct']:.1f}% avg). "
            f"During {peak_m} peak, {calmest_peak['listing_name']} is calmest ({calmest_peak['occupancy_rate_pct']:.1f}% occ); "
            "pick a Planned Travel Month above for a trip-specific verdict."
        )

    # Price mode (pure £ metrics)
    low_row = cohort_monthly.loc[cohort_monthly["avg_seasonal_price_gbp"].idxmin()]
    peak_row = cohort_monthly.loc[cohort_monthly["avg_seasonal_price_gbp"].idxmax()]
    low_m = MONTH_LABELS[int(low_row["month"]) - 1]
    peak_m_num = int(peak_row["month"])
    peak_m = MONTH_LABELS[peak_m_num - 1]

    # Months where ALL compared stays stay within budget_cap
    safe_months: list[int] = []
    if budget_cap is not None:
        max_by_m = comp.groupby("month")["avg_seasonal_price_gbp"].max()
        safe_months = [int(m) for m, val in max_by_m.items() if float(val) <= budget_cap]

    if pm:
        m_lbl = MONTH_LABELS[pm - 1]
        sub = comp[comp["month"] == pm].sort_values("avg_seasonal_price_gbp", ascending=True)
        if sub.empty:
            return f"No seasonal price records available for {m_lbl}."
        cheapest = sub.iloc[0]
        if budget_cap is None:
            priciest = sub.iloc[-1]
            return (
                f"{m_lbl} trip — Most affordable: {cheapest['listing_name']} (£{cheapest['avg_seasonal_price_gbp']:.0f}/nt) "
                f"vs. highest £{priciest['avg_seasonal_price_gbp']:.0f}/nt."
            )
        within = sub[sub["avg_seasonal_price_gbp"] <= budget_cap]
        if len(within) == len(sub):
            return (
                f"{m_lbl} trip — All {len(sub)} compared stays fit your £{budget_cap:.0f}/nt budget; "
                f"{cheapest['listing_name']} is most affordable (£{cheapest['avg_seasonal_price_gbp']:.0f}/nt)."
            )
        if len(within) > 0:
            over_count = len(sub) - len(within)
            return (
                f"{m_lbl} trip — Most affordable: {cheapest['listing_name']} (£{cheapest['avg_seasonal_price_gbp']:.0f}/nt). "
                f"{len(within)} of {len(sub)} compared stays fit your £{budget_cap:.0f}/nt budget ({over_count} surge above)."
            )
        over_by = float(cheapest["avg_seasonal_price_gbp"]) - budget_cap
        alt_txt = (
            f" Shift to {_format_month_ranges(safe_months)} to keep all {len(sub)} within £{budget_cap:.0f}/nt."
            if safe_months else f" {low_m} offers the lowest rates (£{low_row['avg_seasonal_price_gbp']:.0f}/nt avg)."
        )
        return (
            f"{m_lbl} trip — Lowest is {cheapest['listing_name']} (£{cheapest['avg_seasonal_price_gbp']:.0f}/nt, "
            f"+£{over_by:.0f} over your £{budget_cap:.0f}/nt budget).{alt_txt}"
        )

    peak_sub = comp[comp["month"] == peak_m_num].sort_values("avg_seasonal_price_gbp", ascending=True)
    cheapest_peak = peak_sub.iloc[0]
    if budget_cap is not None and len(safe_months) == 12:
        return (
            f"Flexible dates — All {len(target)} compared stays remain within your £{budget_cap:.0f}/nt budget year-round; "
            f"lowest rates are in {low_m} (£{low_row['avg_seasonal_price_gbp']:.0f}/nt avg)."
        )
    if budget_cap is not None and safe_months:
        return (
            f"Flexible dates — All {len(target)} compared stays fit your £{budget_cap:.0f}/nt budget in {_format_month_ranges(safe_months)}. "
            f"During {peak_m} peak, {cheapest_peak['listing_name']} is lowest (£{cheapest_peak['avg_seasonal_price_gbp']:.0f}/nt)."
        )
    return (
        f"Flexible dates — {low_m} offers the lowest seasonal prices (£{low_row['avg_seasonal_price_gbp']:.0f}/nt avg). "
        f"In {peak_m} peak, {cheapest_peak['listing_name']} is most affordable (£{cheapest_peak['avg_seasonal_price_gbp']:.0f}/nt)."
    )


# ============================================================
# 3. Plotly Line Chart Builder (Global-Filter Aware)
# ============================================================
def build_seasonal_trend_figure(
    db_path: str | Path = DEFAULT_DB_PATH,
    selected_boroughs: Optional[str | Sequence[str]] = None,
    area_safety_range: Optional[tuple[float, float]] = None,
    facility_safety_range: Optional[tuple[float, float]] = None,
    budget_range: Optional[tuple[float, float]] = None,
    max_distance_m: Optional[float] = None,
    max_walk_min: Optional[float] = None,
    property_types: Optional[Sequence[str]] = None,
    priority_factor_ids: Optional[Sequence[int]] = None,
    unknown_score: Optional[float] = None,
    selected_listings: Optional[Sequence[str]] = None,
    metric: str = "occupancy",
    planned_month: Optional[int] = None,
    show_market_baseline: bool = False,
) -> go.Figure:
    """
    Build the Peak Seasonal Trend Plotly Figure fully synchronized with all global filters.
    """
    filtered_meta, seasonal_df, cohort_monthly, market_monthly = load_filtered_seasonal_data(
        db_path=db_path,
        selected_boroughs=selected_boroughs,
        area_safety_range=area_safety_range,
        facility_safety_range=facility_safety_range,
        budget_range=budget_range,
        max_distance_m=max_distance_m,
        max_walk_min=max_walk_min,
        property_types=property_types,
        priority_factor_ids=priority_factor_ids,
        unknown_score=unknown_score,
    )

    borough_list = _normalize_borough_selection(selected_boroughs)
    if len(borough_list) == 1:
        area_label = borough_list[0]
    elif len(borough_list) > 1:
        area_label = f"{len(borough_list)} Selected Boroughs"
    else:
        area_label = "All London Boroughs"

    # Build concise active-filter subtitle badge (only show narrowed filters to reduce noise)
    filter_tags = [f"{len(filtered_meta)} matching stays"]
    if budget_range is not None and (budget_range[0] > 0 or budget_range[1] < 280):
        if budget_range[0] <= 0:
            filter_tags.append(f"Budget ≤ £{int(budget_range[1])}")
        else:
            filter_tags.append(f"Budget £{int(budget_range[0])}–£{int(budget_range[1])}")
    if area_safety_range is not None and (area_safety_range[0] > 0 or area_safety_range[1] < 10):
        filter_tags.append(f"Area Safety ≥ {area_safety_range[0]:.1f}")
    if facility_safety_range is not None and (facility_safety_range[0] > 0 or facility_safety_range[1] < 10):
        filter_tags.append(f"Facility Safety ≥ {facility_safety_range[0]:.1f}")
    if max_distance_m is not None and max_distance_m < 1200:
        filter_tags.append(f"Tube ≤ {int(max_distance_m)}m")
    elif max_walk_min is not None:
        filter_tags.append(f"Tube ≤ {max_walk_min:.0f} min walk")
    subtitle_text = "  ·  ".join(filter_tags)

    fig = go.Figure()

    # Graceful empty state with specific diagnostic guidance when a borough fails area-safety threshold
    if filtered_meta.empty or seasonal_df.empty:
        empty_detail = "Try expanding your Budget, Distance to Tube, or Safety Score thresholds."
        if len(borough_list) == 1 and area_safety_range is not None and area_safety_range[0] > 0:
            with _connect(db_path) as conn:
                b_row = conn.execute(
                    "SELECT neighborhood_safety_score FROM v_neighborhood_map_summary WHERE neighborhood_name = ?",
                    (borough_list[0],),
                ).fetchone()
            if b_row is not None and float(b_row[0]) < float(area_safety_range[0]):
                b_sc = float(b_row[0])
                empty_detail = (
                    f"{borough_list[0]}'s neighborhood safety score is {b_sc:.1f}/10, "
                    f"below your current minimum (≥ {area_safety_range[0]:.1f}).<br>"
                    f"Lower 'Minimum neighborhood safety' to ≤ {math.floor(b_sc * 2) / 2:.1f} or switch to 'All districts'."
                )
        fig.add_annotation(
            text=(
                "<b>No accommodations match all active filters.</b><br>"
                f"{empty_detail}"
            ),
            xref="paper", yref="paper", x=0.5, y=0.5,
            showarrow=False,
            font=dict(size=14, color="#64748B"),
            align="center",
        )
        fig.update_layout(
            title=dict(
                text=f"Peak Seasonal Trend — {area_label}<br><sup>{subtitle_text}</sup>",
                font=dict(size=16, color="#1E1B4B"),
                x=0.01,
            ),
            template="plotly_white",
            xaxis=dict(visible=False),
            yaxis=dict(visible=False),
            margin=dict(l=40, r=25, t=75, b=40),
        )
        return fig

    is_price = (metric == "price")
    y_acc_col = "avg_seasonal_price_gbp" if is_price else "occupancy_rate_pct"
    y_avg_col = "avg_seasonal_price_gbp" if is_price else "avg_occupancy_rate_pct"
    y_min_col = "min_seasonal_price_gbp" if is_price else "min_occupancy_rate_pct"
    y_max_col = "max_seasonal_price_gbp" if is_price else "max_occupancy_rate_pct"

    # Determine which filtered stays to draw as individual lines
    valid_names = set(filtered_meta["listing_name"].tolist())
    if selected_listings:
        target_listings = [n for n in selected_listings if n in valid_names][:5]
        if not target_listings:
            target_listings = pick_default_representative_listings(filtered_meta, max_listings=3)
    else:
        target_listings = pick_default_representative_listings(filtered_meta, max_listings=3)

    # 1. Dynamic Peak/Highest & Quietest/Lowest Month Shaded Columns (+ prominent Planned Travel Month)
    pm = int(planned_month) if (planned_month and 1 <= int(planned_month) <= 12) else 0
    peak_m_num = int(cohort_monthly.loc[cohort_monthly[y_avg_col].idxmax(), "month"])
    low_m_num = int(cohort_monthly.loc[cohort_monthly[y_avg_col].idxmin(), "month"])
    peak_tag = "Highest" if is_price else "Peak"
    low_tag = "Lowest" if is_price else "Quietest"

    if peak_m_num != pm:
        peak_x0, peak_x1 = max(0.6, peak_m_num - 0.42), min(12.45, peak_m_num + 0.42)
        fig.add_vrect(
            x0=peak_x0, x1=peak_x1,
            fillcolor="#70449a", opacity=0.13, line_width=0,
            layer="below",
        )
        fig.add_annotation(
            x=(peak_x0 + peak_x1) / 2.0, y=1.02, xref="x", yref="paper",
            text=f"<b>{peak_tag} ({MONTH_LABELS[peak_m_num - 1]})</b>",
            showarrow=False,
            yanchor="bottom",
            font=dict(size=11.5, color="#70449a"),
        )

    if low_m_num != peak_m_num and low_m_num != pm:
        low_x0, low_x1 = max(0.6, low_m_num - 0.42), min(12.45, low_m_num + 0.42)
        fig.add_vrect(
            x0=low_x0, x1=low_x1,
            fillcolor="#4F9A8A", opacity=0.14, line_width=0,
            layer="below",
        )
        fig.add_annotation(
            x=(low_x0 + low_x1) / 2.0, y=1.02, xref="x", yref="paper",
            text=f"<b>{low_tag} ({MONTH_LABELS[low_m_num - 1]})</b>",
            showarrow=False,
            yanchor="bottom",
            font=dict(size=11.5, color="#3D7D6F"),
        )

    if pm:
        pm_x0, pm_x1 = max(0.6, pm - 0.42), min(12.45, pm + 0.42)
        fig.add_vrect(
            x0=pm_x0, x1=pm_x1,
            fillcolor="#C89B54", opacity=0.22,
            line_width=1.5, line_color="#B8862D",
            layer="below",
        )
        fig.add_vline(
            x=pm,
            line_dash="dash",
            line_color="#9A702E",
            line_width=1.8,
            opacity=0.85,
        )
        if pm == peak_m_num:
            trip_lbl = f"<b>★ Your trip · {peak_tag} ({MONTH_LABELS[pm - 1]})</b>"
        elif pm == low_m_num:
            trip_lbl = f"<b>★ Your trip · {low_tag} ({MONTH_LABELS[pm - 1]})</b>"
        else:
            trip_lbl = f"<b>★ Your trip ({MONTH_LABELS[pm - 1]})</b>"
        fig.add_annotation(
            x=(pm_x0 + pm_x1) / 2.0, y=1.02, xref="x", yref="paper",
            text=trip_lbl,
            showarrow=False,
            yanchor="bottom",
            bgcolor="#FEF3C7",
            bordercolor="#C89B54",
            borderwidth=1,
            borderpad=3,
            font=dict(size=11.5, color="#8A5E14"),
        )

    # 2. Cohort Average Reference Line
    if len(filtered_meta) > 1:
        avg_hover = (
            "<b>£%{customdata[1]:.0f}/nt</b> avg (%{customdata[2]} stays)<extra>Cohort Avg</extra>"
            if is_price else
            "<b>%{customdata[0]:.1f}%</b> avg (%{customdata[2]} stays)<extra>Cohort Avg</extra>"
        )
        fig.add_trace(go.Scatter(
            x=cohort_monthly["month"],
            y=cohort_monthly[y_avg_col],
            mode="lines",
            line=dict(color="#8C8299", width=1.8, dash="dash", shape="spline", smoothing=0.45),
            name=f"Cohort Avg ({len(filtered_meta)} stays)",
            customdata=cohort_monthly[["avg_occupancy_rate_pct", "avg_seasonal_price_gbp", "listing_count"]],
            hovertemplate=avg_hover,
        ))

    # 3. Optional Unfiltered Market Baseline (disabled by default to keep chart clean)
    if (
        show_market_baseline
        and not market_monthly.empty
        and int(market_monthly["listing_count"].iloc[0]) > len(filtered_meta)
    ):
        fig.add_trace(go.Scatter(
            x=market_monthly["month"],
            y=market_monthly[y_avg_col],
            mode="lines",
            line=dict(color="#CBD5E1", width=1.5, dash="dot", shape="spline", smoothing=0.45),
            name=f"{area_label} Overall Avg",
            customdata=market_monthly[["avg_occupancy_rate_pct", "avg_seasonal_price_gbp", "listing_count"]],
            hovertemplate=(
                "%{customdata[0]:.1f}% · £%{customdata[1]:.0f}/nt (%{customdata[2]} stays)"
                f"<extra>{area_label} Avg</extra>"
            ),
        ))

    # 4. Individual Filtered Accommodation Lines (crisp 1-line unified hover!)
    for idx, name in enumerate(target_listings):
        sub = seasonal_df[seasonal_df["listing_name"] == name].sort_values("month")
        if sub.empty:
            continue
        prof = sub["demand_profile"].iloc[0]
        color = LINE_COLORS[idx % len(LINE_COLORS)]
        stay_hover = (
            "<b>£%{customdata[1]:.0f}/nt</b> · %{customdata[3]} (Fac %{customdata[6]:.1f})"
            f"<extra>{name}</extra>"
            if is_price else
            "<b>%{customdata[0]:.1f}%</b> · %{customdata[3]} (Fac %{customdata[6]:.1f})"
            f"<extra>{name}</extra>"
        )

        marker_sizes = [10 if (pm and int(m) == pm) else 6 for m in sub["month"]]
        fig.add_trace(go.Scatter(
            x=sub["month"],
            y=sub[y_acc_col],
            mode="lines+markers",
            name=f"{name} · {prof}",
            line=dict(color=color, width=2.8, shape="spline", smoothing=0.45),
            marker=dict(size=marker_sizes, color=color, line=dict(width=1.5, color="#FFFFFF")),
            customdata=sub[[
                "occupancy_rate_pct",
                "avg_seasonal_price_gbp",
                "season_tier",
                "demand_profile",
                "neighborhood_name",
                "neighborhood_safety_score",
                "facility_safety_score",
                "nearest_station",
                "distance_to_station_m",
                "walk_time_min",
                "nightly_price",
            ]],
            hovertemplate=stay_hover,
        ))

    # 5. Decision Threshold Reference Line (85% high-demand OR user's nightly budget!)
    if is_price:
        title_metric = "Seasonal Nightly Price Trend (£)"
        plotted_max = max(
            [float(cohort_monthly[y_avg_col].max())]
            + [
                float(seasonal_df.loc[seasonal_df["listing_name"] == n, y_acc_col].max())
                for n in target_listings
                if not seasonal_df.loc[seasonal_df["listing_name"] == n].empty
            ]
        )
        plotted_min = min(
            [float(cohort_monthly[y_avg_col].min())]
            + [
                float(seasonal_df.loc[seasonal_df["listing_name"] == n, y_acc_col].min())
                for n in target_listings
                if not seasonal_df.loc[seasonal_df["listing_name"] == n].empty
            ]
        )
        budget_cap = float(budget_range[1]) if (budget_range is not None and budget_range[1] is not None) else None
        if budget_cap is not None and budget_cap > 0:
            fig.add_hline(
                y=budget_cap,
                line_dash="dot",
                line_color="#70449a",
                line_width=1.8,
                opacity=0.85,
                annotation_text=f"Your budget (£{budget_cap:.0f}/nt) · Above = peak surge",
                annotation_position="top right",
                annotation_font=dict(size=10.5, color="#70449a"),
                annotation_bgcolor="rgba(255,255,255,0.88)",
            )
            y_top = max(plotted_max, budget_cap) * 1.12
        else:
            y_top = plotted_max * 1.10
        y_bot = max(0.0, plotted_min * 0.85)
        yaxis_cfg = dict(
            title="Estimated Seasonal Price (£ / night)",
            range=[y_bot, y_top],
            tickprefix="£",
            gridcolor="#F1F5F9",
            griddash="dot",
            zeroline=False,
            showline=False,
        )
    else:
        title_metric = "Monthly Occupancy Rate (%)"
        fig.add_hline(
            y=85,
            line_dash="dot",
            line_color="#9E4E67",
            line_width=1.6,
            opacity=0.85,
            annotation_text="85% · High demand (Book early)",
            annotation_position="top right",
            annotation_font=dict(size=10.5, color="#9E4E67"),
            annotation_bgcolor="rgba(255,255,255,0.88)",
        )
        yaxis_cfg = dict(
            title="Occupancy Rate (%)",
            range=[15, 106],
            ticksuffix="%",
            dtick=20,
            gridcolor="#F1F5F9",
            griddash="dot",
            zeroline=False,
            showline=False,
        )

    fig.update_layout(
        title=dict(
            text=f"{title_metric} — {area_label}<br><sup style='color:#64748B;font-weight:400'>{subtitle_text}</sup>",
            font=dict(size=15, color="#302b36"),
            x=0.0,
            y=0.97,
        ),
        xaxis=dict(
            tickmode="array",
            tickvals=list(range(1, 13)),
            ticktext=MONTH_LABELS,
            title="",
            showgrid=False,
            showline=True,
            linecolor="#E2E8F0",
            range=[0.6, 12.45],
        ),
        yaxis=yaxis_cfg,
        hovermode="x unified",
        hoverlabel=dict(
            bgcolor="rgba(255,255,255,0.97)",
            bordercolor="#dfd5ec",
            font=dict(size=12, color="#1E293B"),
        ),
        template="plotly_white",
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.12,
            xanchor="left",
            x=0,
            font=dict(size=11.5, color="#334155"),
            tracegroupgap=8,
        ),
        margin=dict(l=58, r=20, t=88, b=72),
    )

    return fig


# ============================================================
# 4. Dash UI Builders (Global Filter Panel + Chart 4 Section)
# ============================================================
def build_global_filter_panel(db_path: str | Path = DEFAULT_DB_PATH):
    """
    Full standalone global filter bar (used when running seasonal_trend.py standalone,
    or as a reference template for aligning global filter IDs in app.py).
    """
    from dash import dcc, html

    meta = load_filter_metadata(db_path)
    fac_options = [
        {"label": f"{r['factor_name']} ({r['category']})", "value": int(r["factor_id"])}
        for _, r in meta["facilities_df"].iterrows()
    ]

    panel_style = {
        "backgroundColor": "#FFFFFF",
        "border": "1px solid #E2E8F0",
        "borderRadius": "14px",
        "padding": "18px 22px",
        "marginBottom": "18px",
        "boxShadow": "0 4px 14px rgba(30, 27, 75, 0.05)",
        "fontFamily": "Inter, system-ui, -apple-system, sans-serif",
    }
    lbl_style = {"fontSize": "12px", "fontWeight": "600", "color": "#475569", "marginBottom": "4px", "display": "block"}

    return html.Div(
        id="global-filter-panel",
        style=panel_style,
        children=[
            html.Div(
                style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "12px"},
                children=[
                    html.H4("Global Dashboard Filters (Synchronized with Chart 4)", style={"margin": 0, "color": "#1E1B4B"}),
                    html.Span(
                        id="global-matched-badge",
                        style={
                            "backgroundColor": "#EDE9FE", "color": "#5B21B6",
                            "padding": "4px 12px", "borderRadius": "999px",
                            "fontSize": "12px", "fontWeight": "700",
                        },
                    ),
                ],
            ),
            # Row 1: Borough + Top-5 Priority Safety Facilities
            html.Div(
                style={"display": "flex", "flexWrap": "wrap", "gap": "14px", "marginBottom": "14px"},
                children=[
                    html.Div(style={"flex": "1", "minWidth": "240px"}, children=[
                        html.Label("Neighborhood / Borough (from Heatmap or Multi-Select)", style=lbl_style),
                        dcc.Dropdown(
                            id="global-borough-filter",
                            options=[{"label": b, "value": b} for b in meta["boroughs"]],
                            value=[],
                            multi=True,
                            placeholder="All London Boroughs (or select specific areas)...",
                        ),
                    ]),
                    html.Div(style={"flex": "2", "minWidth": "340px"}, children=[
                        html.Label("Top 5 Priority Safety Facilities (Order = Weight: 30% / 25% / 20% / 15% / 10%)", style=lbl_style),
                        dcc.Dropdown(
                            id="global-priority-factors",
                            options=fac_options,
                            value=meta["default_top5_ids"],
                            multi=True,
                            placeholder="Select up to 5 safety facilities in priority order...",
                        ),
                    ]),
                ],
            ),
            # Row 2: 4 Numeric Range Sliders (Area Safety, Facility Safety, Budget, Tube Distance)
            html.Div(
                style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(230px, 1fr))", "gap": "18px"},
                children=[
                    html.Div(children=[
                        html.Label("Neighborhood Safety Score (0–10)", style=lbl_style),
                        dcc.RangeSlider(
                            id="global-area-safety-slider",
                            min=3.0, max=10.0, step=0.5, value=[3.0, 10.0],
                            marks={3: "3", 5: "5", 7: "7", 9: "9", 10: "10"},
                            tooltip={"placement": "bottom", "always_visible": False},
                        ),
                    ]),
                    html.Div(children=[
                        html.Label("Weighted Facility Safety Score (0–10)", style=lbl_style),
                        dcc.RangeSlider(
                            id="global-facility-safety-slider",
                            min=0.0, max=10.0, step=0.5, value=[0.0, 10.0],
                            marks={0: "0", 2.5: "2.5", 5: "5", 7.5: "7.5", 10: "10"},
                            tooltip={"placement": "bottom", "always_visible": False},
                        ),
                    ]),
                    html.Div(children=[
                        html.Label("Nightly Budget (£ GBP)", style=lbl_style),
                        dcc.RangeSlider(
                            id="global-budget-slider",
                            min=50, max=300, step=10, value=[50, 300],
                            marks={50: "£50", 120: "£120", 200: "£200", 300: "£300"},
                            tooltip={"placement": "bottom", "always_visible": False},
                        ),
                    ]),
                    html.Div(children=[
                        html.Label("Max Distance to Nearest Tube Station (m)", style=lbl_style),
                        dcc.Slider(
                            id="global-distance-slider",
                            min=300, max=3200, step=100, value=3200,
                            marks={500: "500m", 1000: "1km", 2000: "2km", 3200: "All"},
                            tooltip={"placement": "bottom", "always_visible": False},
                        ),
                    ]),
                ],
            ),
        ],
    )


def build_seasonal_section(db_path: str | Path = DEFAULT_DB_PATH):
    """
    Return the Dash Card for Chart 4 (Peak Seasonal Trend).
    Can be dropped directly into app.py below Chart 3 (Radar Comparison).
    """
    from dash import dcc, html

    filtered_meta, seasonal_df, cohort_monthly, _ = load_filtered_seasonal_data(db_path=db_path)
    default_picks = pick_default_representative_listings(filtered_meta, max_listings=3)
    insights = compute_seasonal_insights(filtered_meta, seasonal_df, cohort_monthly)
    initial_verdict = compute_booking_verdict(
        filtered_meta, seasonal_df, cohort_monthly,
        selected_listings=default_picks, metric="occupancy", planned_month=0,
    )
    month_options = [{"label": "All year (flexible)", "value": 0}] + [
        {"label": m, "value": i} for i, m in enumerate(MONTH_LABELS, start=1)
    ]

    listing_options = [
        {
            "label": (
                f"{r['listing_name']} ({r['neighborhood_name']} · £{r['nightly_price']:.0f} · "
                f"Fac {r['facility_safety_score']:.1f})"
            ),
            "value": r["listing_name"],
        }
        for _, r in filtered_meta.iterrows()
    ]

    card_style = {
        "backgroundColor": "#FFFFFF",
        "border": "1px solid #e2dce8",
        "borderRadius": "10px",
        "padding": "20px 24px",
        "fontFamily": "Arial, sans-serif",
    }
    kpi_style = {
        "flex": "1",
        "minWidth": "190px",
        "backgroundColor": "#faf8fc",
        "border": "1px solid #e9e2f0",
        "borderLeft": "3px solid #70449a",
        "borderRadius": "8px",
        "padding": "10px 14px",
    }

    return html.Div(
        id="seasonal-trend-section",
        style=card_style,
        children=[
            html.Div(
                style={"marginBottom": "14px"},
                children=[
                    html.H2(
                        "Peak Seasonal Trend",
                        style={"margin": "0 0 4px 0", "color": "#302b36"},
                    ),
                    html.P(
                        [
                            html.Strong("When should I book? "),
                            "Track 2025 monthly demand and price surges against your budget and travel month.",
                        ],
                        style={"margin": "0", "color": "#625b69", "fontSize": "0.9rem"},
                    ),
                ],
            ),
            html.Div(
                style={"display": "flex", "flexWrap": "wrap", "gap": "14px", "alignItems": "flex-end", "marginBottom": "14px"},
                children=[
                    html.Div(
                        style={"minWidth": "280px", "flex": "2.2"},
                        children=[
                            html.Label("Compare Matching Accommodations (default: Top 3 safest · up to 5)", style={"fontSize": "12px", "fontWeight": "600", "color": "#475569", "display": "block", "marginBottom": "6px"}),
                            dcc.Dropdown(
                                id="seasonal-listing-dropdown",
                                options=listing_options,
                                value=default_picks,
                                multi=True,
                                placeholder="Default shows your Top 3 safest stays — pick up to 5...",
                            ),
                        ],
                    ),
                    html.Div(
                        style={"minWidth": "175px", "flex": "0.8"},
                        children=[
                            html.Label("Planned Travel Month", style={"fontSize": "12px", "fontWeight": "600", "color": "#475569", "display": "block", "marginBottom": "6px"}),
                            dcc.Dropdown(
                                id="seasonal-travel-month",
                                options=month_options,
                                value=0,
                                clearable=False,
                                searchable=False,
                            ),
                        ],
                    ),
                    html.Div(
                        style={"minWidth": "210px"},
                        children=[
                            html.Label("Display Metric", style={"fontSize": "12px", "fontWeight": "600", "color": "#475569", "display": "block", "marginBottom": "6px"}),
                            dcc.RadioItems(
                                id="seasonal-metric-radio",
                                options=[
                                    {"label": " Occupancy (%)", "value": "occupancy"},
                                    {"label": " Seasonal Price (£)", "value": "price"},
                                ],
                                value="occupancy",
                                inline=True,
                                inputStyle={"marginRight": "4px", "marginLeft": "10px"},
                                style={"fontSize": "13px", "color": "#1E293B"},
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(
                id="seasonal-kpi-row",
                style={"display": "flex", "flexWrap": "wrap", "gap": "12px", "marginBottom": "10px"},
                children=[
                    html.Div(style={**kpi_style, "borderLeft": "3px solid #70449a"}, children=[
                        html.Div(insights["peak_label"], id="kpi-peak-label", style={"fontSize": "11px", "color": "#625b69", "fontWeight": "600"}),
                        html.Div(insights["peak_month_text"], id="kpi-peak-month", style={"fontSize": "13px", "fontWeight": "700", "color": "#70449a", "marginTop": "2px"}),
                    ]),
                    html.Div(style={**kpi_style, "borderLeft": "3px solid #4F9A8A"}, children=[
                        html.Div(insights["low_label"], id="kpi-offpeak-label", style={"fontSize": "11px", "color": "#625b69", "fontWeight": "600"}),
                        html.Div(insights["offpeak_month_text"], id="kpi-offpeak-month", style={"fontSize": "13px", "fontWeight": "700", "color": "#3D7D6F", "marginTop": "2px"}),
                    ]),
                    html.Div(style={**kpi_style, "borderLeft": "3px solid #9b74be"}, children=[
                        html.Div(insights["swing_label"], id="kpi-swing-label", style={"fontSize": "11px", "color": "#625b69", "fontWeight": "600"}),
                        html.Div(insights["swing_text"], id="kpi-price-swing", style={"fontSize": "13px", "fontWeight": "700", "color": "#302b36", "marginTop": "2px"}),
                    ]),
                ],
            ),
            html.Div(
                [
                    html.Strong("Booking Verdict: ", style={"color": "#70449a"}),
                    html.Span(initial_verdict, id="seasonal-booking-verdict"),
                ],
                style={
                    "backgroundColor": "#f6f2fb",
                    "border": "1px solid #dfd5ec",
                    "borderRadius": "8px",
                    "padding": "9px 14px",
                    "fontSize": "0.87rem",
                    "color": "#302b36",
                    "lineHeight": "1.45",
                    "marginBottom": "12px",
                },
            ),
            dcc.Graph(
                id="peak-seasonal-trend-chart",
                figure=build_seasonal_trend_figure(db_path=db_path, selected_listings=default_picks),
                config={"displayModeBar": "hover", "displaylogo": False, "responsive": True},
                style={"height": "460px"},
            ),
        ],
    )


def register_seasonal_callbacks(
    app,
    db_path: str | Path = DEFAULT_DB_PATH,
    borough_input: tuple[str, str] = ("global-borough-filter", "value"),
    area_safety_input: Optional[tuple[str, str]] = ("global-area-safety-slider", "value"),
    facility_safety_input: Optional[tuple[str, str]] = ("global-facility-safety-slider", "value"),
    budget_input: Optional[tuple[str, str]] = ("global-budget-slider", "value"),
    distance_input: Optional[tuple[str, str]] = ("global-distance-slider", "value"),
    priority_factors_input: Optional[tuple[str, str]] = ("global-priority-factors", "value"),
    matched_badge_output: Optional[tuple[str, str]] = ("global-matched-badge", "children"),
    distance_unit: str = "meters",  # 'meters' or 'minutes'
    unknown_score: Optional[float] = None,
):
    """
    Register flexible Dash callbacks connecting Chart 4 to ALL global filters in app.py.
    Pass None for any filter that does not exist yet in app.py; it will safely default to no restriction.
    """
    from dash import Input, Output

    # Dynamically assemble active global Inputs so integration with app.py never breaks on missing IDs
    filter_specs: list[tuple[str, tuple[str, str]]] = []
    if borough_input:
        filter_specs.append(("boroughs", borough_input))
    if area_safety_input:
        filter_specs.append(("area_safety", area_safety_input))
    if facility_safety_input:
        filter_specs.append(("facility_safety", facility_safety_input))
    if budget_input:
        filter_specs.append(("budget", budget_input))
    if distance_input:
        filter_specs.append(("distance", distance_input))
    if priority_factors_input:
        filter_specs.append(("priority_factors", priority_factors_input))

    global_inputs = [Input(comp_id, prop) for _, (comp_id, prop) in filter_specs]

    def _unpack_filters(values) -> dict:
        kv = {name: val for (name, _), val in zip(filter_specs, values)}

        # Normalize scalar vs 2-tuple ranges safely
        def _to_range(v, max_default):
            if v is None:
                return None
            if isinstance(v, (list, tuple)) and len(v) == 2:
                return (float(v[0]), float(v[1]))
            return (float(v), float(max_default))

        dist_val = kv.get("distance")
        max_dist_m = float(dist_val) if (dist_val is not None and distance_unit == "meters") else None
        max_walk = float(dist_val) if (dist_val is not None and distance_unit == "minutes") else None

        budget_v = kv.get("budget")
        if budget_v is not None and not isinstance(budget_v, (list, tuple)):
            budget_range = (0.0, float(budget_v))
        else:
            budget_range = _to_range(budget_v, 1000.0)

        return dict(
            selected_boroughs=kv.get("boroughs"),
            area_safety_range=_to_range(kv.get("area_safety"), 10.0),
            facility_safety_range=_to_range(kv.get("facility_safety"), 10.0),
            budget_range=budget_range,
            max_distance_m=max_dist_m,
            max_walk_min=max_walk,
            priority_factor_ids=kv.get("priority_factors"),
            unknown_score=unknown_score,
        )

    # Callback 1: Whenever ANY global filter changes, update the matching listings dropdown (+ optional count badge)
    sync_outputs = [
        Output("seasonal-listing-dropdown", "options"),
        Output("seasonal-listing-dropdown", "value"),
    ]
    if matched_badge_output:
        sync_outputs.append(Output(matched_badge_output[0], matched_badge_output[1]))

    @app.callback(*sync_outputs, *global_inputs)
    def _sync_filtered_listings(*filter_vals):
        kwargs = _unpack_filters(filter_vals)
        filtered_meta = filter_accommodations(db_path=db_path, **kwargs)
        options = [
            {
                "label": (
                    f"{r['listing_name']} ({r['neighborhood_name']} · £{r['nightly_price']:.0f} · "
                    f"Fac {r['facility_safety_score']:.1f})"
                ),
                "value": r["listing_name"],
            }
            for _, r in filtered_meta.iterrows()
        ]
        default_picks = pick_default_representative_listings(filtered_meta, max_listings=3)
        badge_txt = f"{len(filtered_meta)} / 132 stays matched"
        if matched_badge_output:
            return options, default_picks, badge_txt
        return options, default_picks

    # Callback 2: Update Chart 4 figure + 3 metric-consistent KPI cards + Booking Verdict
    @app.callback(
        Output("peak-seasonal-trend-chart", "figure"),
        Output("kpi-peak-label", "children"),
        Output("kpi-peak-month", "children"),
        Output("kpi-offpeak-label", "children"),
        Output("kpi-offpeak-month", "children"),
        Output("kpi-swing-label", "children"),
        Output("kpi-price-swing", "children"),
        Output("seasonal-booking-verdict", "children"),
        *global_inputs,
        Input("seasonal-listing-dropdown", "value"),
        Input("seasonal-metric-radio", "value"),
        Input("seasonal-travel-month", "value"),
    )
    def _update_seasonal_visuals(*args):
        n_global = len(global_inputs)
        filter_vals = args[:n_global]
        selected_listings = args[n_global]
        metric = args[n_global + 1] or "occupancy"
        planned_month = args[n_global + 2] or 0

        kwargs = _unpack_filters(filter_vals)
        filtered_meta, seasonal_df, cohort_monthly, _ = load_filtered_seasonal_data(
            db_path=db_path, **kwargs
        )
        fig = build_seasonal_trend_figure(
            db_path=db_path,
            selected_listings=selected_listings,
            metric=metric,
            planned_month=planned_month,
            **kwargs,
        )
        ins = compute_seasonal_insights(
            filtered_meta, seasonal_df, cohort_monthly, metric=metric
        )
        verdict = compute_booking_verdict(
            filtered_meta,
            seasonal_df,
            cohort_monthly,
            selected_listings=selected_listings,
            metric=metric,
            planned_month=planned_month,
            budget_range=kwargs.get("budget_range"),
        )
        return (
            fig,
            ins["peak_label"],
            ins["peak_month_text"],
            ins["low_label"],
            ins["offpeak_month_text"],
            ins["swing_label"],
            ins["swing_text"],
            verdict,
        )


if __name__ == "__main__":
    try:
        import dash
        from dash import html

        app = dash.Dash(__name__)
        app.title = "Peak Seasonal Trend — Full Global Filter Preview"
        app.layout = html.Div(
            style={
                "maxWidth": "1200px",
                "margin": "24px auto",
                "padding": "0 16px 36px 16px",
                "backgroundColor": "#F8FAFC",
            },
            children=[
                build_global_filter_panel(db_path=DEFAULT_DB_PATH),
                build_seasonal_section(db_path=DEFAULT_DB_PATH),
            ],
        )
        register_seasonal_callbacks(app, db_path=DEFAULT_DB_PATH)
        print("Starting full-filter Dash preview at http://127.0.0.1:8050 ...")
        app.run(debug=True)
    except ImportError:
        print("Dash not installed; opening filtered Plotly chart preview in browser...")
        fig = build_seasonal_trend_figure(
            db_path=DEFAULT_DB_PATH,
            selected_boroughs=["Camden", "Southwark"],
            budget_range=(80, 180),
            facility_safety_range=(6.0, 10.0),
            max_distance_m=1200,
        )
        fig.show()
