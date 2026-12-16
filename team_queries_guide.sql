-- ============================================================
-- London Travel Safety Dashboard (Strict 3NF Final) - Teammate Queries
-- ============================================================

-- [Chart 1 - Sinciya] Geographical Safety Heatmap
-- incident_rate_per_1k and composite neighborhood_safety_score are computed dynamically in this View.
SELECT *
FROM v_neighborhood_map_summary
ORDER BY neighborhood_safety_score DESC;

-- [Chart 2 - Dual Safety Matrix / Price vs Safety]
SELECT
    d.accommodation_id,
    d.listing_name,
    d.property_type,
    d.neighborhood_name,
    d.nightly_price,
    d.default_weighted_safety_score AS facility_safety_score,
    d.evidence_coverage_pct,
    m.neighborhood_safety_score
FROM v_default_accommodation_safety d
JOIN v_neighborhood_map_summary m
  ON d.neighborhood_id = m.neighborhood_id
ORDER BY m.neighborhood_safety_score DESC, d.default_weighted_safety_score DESC;

-- [Chart 3 - Angel] Radar Comparison & Dynamic Top-5 Priority Weights
SELECT factor_id, factor_name, category, default_priority_rank
FROM AccommodationSafetyFactor
WHERE factor_type = 'FACILITY'
ORDER BY COALESCE(default_priority_rank, 99), factor_id;

SELECT priority_rank, weight_value, priority_label
FROM SafetyPriorityWeight
ORDER BY priority_rank;

SELECT *
FROM v_latest_facility_evidence
WHERE neighborhood_name = 'Camden';

-- [Chart 4 - Joe] Peak Seasonal Trend Line Chart
-- A) Individual accommodation monthly trends (season_tier computed dynamically in View):
SELECT *
FROM v_accommodation_seasonal_trend
WHERE neighborhood_name = 'Camden'
ORDER BY listing_name, month;

-- B) Borough-level monthly average + min/max range rolled up from accommodations:
SELECT *
FROM v_neighborhood_seasonal_trend
WHERE neighborhood_name = 'Camden'
ORDER BY month;
