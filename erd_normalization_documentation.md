# London Female Solo Travel Safety Dashboard — Database Schema & Normalization (Strict 3NF)

## 1. Entity-Relationship Diagram (ERD)

All **9 base tables** are fully connected via **10 foreign keys** with **0 orphan tables** and **0 circular transitive dependencies**.

```mermaid
erDiagram
    Neighborhood ||--o{ TubeStation : "contains"
    Neighborhood ||--o{ Accommodation : "hosts"
    Neighborhood ||--o{ NeighborhoodSafetyScore : "evaluated_by"
    TubeStation ||--o{ Accommodation : "nearest_station_for"
    Accommodation ||--o{ Review : "receives"
    Accommodation ||--o{ SeasonalOccupancy : "has_monthly_demand"
    Accommodation ||--o{ AccommodationFactor : "evidenced_by"
    SafetyPriorityWeight ||--o| AccommodationSafetyFactor : "default_rank_for"
    AccommodationSafetyFactor ||--o{ AccommodationFactor : "assessed_in"
    Review ||--o{ AccommodationFactor : "supports_review_factor"
```

---

## 2. Normal Form Compliance (1NF, 2NF, 3NF)

### First Normal Form (1NF)
* Every base table defines an explicit primary key (`PK`).
* All attributes store atomic, single-valued data (no repeating groups or comma-separated lists).
* Each `TubeStation` record stores a single primary line, and each `AccommodationFactor` row stores a single dated evidence observation.

### Second Normal Form (2NF)
* All 9 base tables use single-column surrogate primary keys (`INTEGER PRIMARY KEY`), eliminating any possibility of partial dependency on a composite primary key.
* Natural candidate keys with composite uniqueness (`UNIQUE(neighborhood_id, reporting_period)` in `NeighborhoodSafetyScore`, and `UNIQUE(accommodation_id, year, month)` in `SeasonalOccupancy`) have all non-key attributes fully functionally dependent on the entire composite key.

### Third Normal Form (3NF)
* **No Transitive Dependencies on Derived Attributes**:
  * `SeasonalOccupancy` stores only independent monthly observations (`occupancy_rate_pct`, `avg_seasonal_price_gbp`). The derived `season_tier` (`Peak` / `Shoulder` / `Off-Peak`) is removed from the base table and dynamically computed inside the `v_accommodation_seasonal_trend` view.
  * `NeighborhoodSafetyScore` stores only the 3 independent component metrics (`crime_safety_score`, `street_lighting_score`, `nighttime_walkability`). Both `incident_rate_per_1k` (derived from `Neighborhood.incident_count_12m / population_thousands`) and the composite `neighborhood_safety_score` are dynamically computed in the `v_neighborhood_map_summary` view.
  * Euclidean/Haversine distance between an `Accommodation` and its `TubeStation` is computed dynamically at query/application time rather than stored as a redundant column.
* **No Indirect Category Dependency**:
  * `AccommodationSafetyFactor` shares safety dimension categories (`Access & Security`, `Lighting & Surroundings`, `Trust & Verification`) across both `FACILITY` and `REVIEW` factor types so `category` does not functionally determine `factor_type`.
* **No False Triangle Transitive Dependency (`station_id -> neighborhood_id`)**:
  * An accommodation's administrative borough (`Accommodation.neighborhood_id`) is semantically distinct from the administrative borough of its nearest Tube station (`TubeStation.neighborhood_id`), as boundary properties frequently walk across borough borders to the closest station (verified across 22 cross-border stays in the dataset).

---

## 3. Summary of Base Tables & Analytical Views

| Object Type | Name | Purpose |
| :--- | :--- | :--- |
| **Base Table** | `Neighborhood` | 11 London boroughs with demographic, transit, nightlife, and 12-month incident counts |
| **Base Table** | `TubeStation` | 22 London Underground / DLR stations linked to their administrative borough |
| **Base Table** | `Accommodation` | 132 solo-traveler stays with property type, base nightly price, coordinates, and demand profile |
| **Base Table** | `Review` | 264 guest reviews with safety sentiment classification |
| **Base Table** | `SafetyPriorityWeight` | Priority rank weights (`1st` = 0.30 down to `5th` = 0.10) |
| **Base Table** | `AccommodationSafetyFactor` | 13 safety factors (`10 FACILITY`, `3 REVIEW`) with optional default priority rank |
| **Base Table** | `AccommodationFactor` | 1,452 dated facility/review evidence records (`HOST_CONFIRMED`, `HOST_CLAIMED`, `REPORTED_ABSENT`, `UNKNOWN`) |
| **Base Table** | `NeighborhoodSafetyScore` | Period-based component safety scores per borough |
| **Base Table** | `SeasonalOccupancy` | 1,584 monthly occupancy and seasonal pricing records (`132 stays x 12 months`) |
| **SQL View** | `v_neighborhood_map_summary` | Dynamically computes `incident_rate_per_1k` & composite `neighborhood_safety_score` for Chart 1 |
| **SQL View** | `v_latest_facility_evidence` | Deduplicates latest facility status per stay & maps evidence scores (`10 / 8 / 0 / NULL`) |
| **SQL View** | `v_default_accommodation_safety` | Computes default Top-5 weighted facility safety score & evidence coverage % |
| **SQL View** | `v_accommodation_seasonal_trend` | Dynamically derives `season_tier` and joins stay metadata for Chart 4 |
| **SQL View** | `v_neighborhood_seasonal_trend` | Rolls up monthly average, min, and max occupancy & seasonal price per borough |