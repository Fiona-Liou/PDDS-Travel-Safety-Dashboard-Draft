# London Solo Female Travel Safety Dashboard

An interactive Python / Dash application that helps solo female travellers explore and compare London accommodations based on budget, personalized Top-5 safety facility priorities, neighbourhood safety indicators, Tube access, and monthly seasonal demand/pricing trends.

> **Important data limitation:** This is an educational prototype. Accommodation listings, facility evidence, seasonal occupancy/pricing benchmarks, and guest-review-reported concerns are synthetic. Straight-line Tube distances are computed dynamically via Haversine distance and are not verified walking-route times. Safety scores reflect documented facility evidence and synthetic neighbourhood indicators, not verified crime risk or guaranteed personal safety.

## Project Structure

Keep the application modules, database files, and GeoJSON boundaries in the same project root:

```text
PDDS-Travel-Safety-Dashboard-Draft/
├── app.py                                  # Main Dash application, shared filters, and layout integration
├── facility_safety_score.py                # 3NF data loader & personalized Top-5 weighted facility scoring
├── price_safetyscore_scatterplot.py        # Price vs. Facility Safety Score scatter plot
├── safety_score_calculation_description.py # Safety score formula & interpretation panel
├── seasonal_trend.py                       # Peak Seasonal Trend line chart (Occupancy % & Seasonal Price £)
├── Team3_safety_score_analysis.py          # London Borough Geographical Safety Heatmap
├── london_safety_3nf_final.db              # Primary strict-3NF SQLite database (11 London boroughs, 132 stays)
├── female_solo_travel_safety_v2.db         # Legacy SQLite database (retained temporarily for unmigrated views)
├── london_boroughs.geojson                 # Greater London Authority borough boundary polygons
├── requirements.txt                        # Python dependencies
├── README.md                               # Project documentation
└── docs/
    ├── erd_normalization_documentation.md  # Strict 3NF ERD & normalization documentation
    └── team_queries_guide.sql              # Reusable SQL view queries for dashboard visualizations
```

## Core Dashboard Features

- **Shared Filters (Synchronized Across Charts)**
  - **Neighborhood / District** dropdown (`All districts` or any of the 11 London boroughs)
  - **Top 5 Priority Safety Facilities** — 5 ranked dropdown slots (`#1 · 30%`, `#2 · 25%`, `#3 · 20%`, `#4 · 15%`, `#5 · 10%`) with automatic swap on duplicate selection
  - **Maximum budget (£/night)**, **Minimum facility safety score (0–10)**, **Minimum neighborhood safety score (0–10)**, and **Maximum distance to Tube station (m)** sliders
  - **Reset filters** button to restore all overview defaults
- **Visualizations**
  1. **Matching Accommodation Listing** — sortable, paginated table of filtered listings
  2. **Price vs. Facility Safety Score** — scatter plot highlighting stays matching all active filters against budget & safety thresholds
  3. **Geographical Safety Heatmap** — interactive London borough choropleth map with click-to-inspect borough details
  4. **Peak Seasonal Trend** — monthly occupancy (`%`) and seasonal price (`£`) line chart comparing contrasting demand profiles with metric-consistent KPI cards and dynamic Peak / Quietest month highlighting
  5. **Shortlisted Accommodation Safety Comparison** — side-by-side comparison of up to 3 stays

## Database Architecture (Strict 3NF)

The primary database `london_safety_3nf_final.db` covers 11 London boroughs (`Camden`, `Croydon`, `Ealing`, `Greenwich`, `Hackney`, `Islington`, `Lambeth`, `Merton`, `Southwark`, `Tower Hamlets`, `Westminster`) and 132 accommodations (12 per borough), normalized to strict 3NF with pre-built analytical views (`v_neighborhood_map_summary`, `v_latest_facility_evidence`, `v_default_accommodation_safety`, `v_accommodation_seasonal_trend`, `v_neighborhood_seasonal_trend`). See [`docs/erd_normalization_documentation.md`](docs/erd_normalization_documentation.md) and [`docs/team_queries_guide.sql`](docs/team_queries_guide.sql) for schema details and query examples.

## Run Locally

1. Clone the repository and open a terminal in the project root.
2. (Recommended) Create and activate a virtual environment:

   **macOS / Linux**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

   **Windows PowerShell**
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Start the dashboard:
   ```bash
   python app.py
   ```

5. Open `http://127.0.0.1:8050/` in your browser. Press `Ctrl + C` to stop the server.

## Safety Score & Interpretation

- **Neighborhood Safety Score (0–10):** Weighted composite of crime safety (65%), street lighting (15%), and nighttime walkability (20%).
- **Facility Safety Score (0–10):** Personalized weighted average across the user's Top 5 ranked priority facilities (30% / 25% / 20% / 15% / 10%). `HOST_CONFIRMED` = 10, `HOST_CLAIMED` = 8, `REPORTED_ABSENT` = 0; `UNKNOWN` entries are excluded from the denominator and surfaced via **Evidence Coverage (%)**.

## Data & Map Attribution

Borough boundaries are sourced from the Greater London Authority (Open Government Licence; contains OS data © Crown copyright and database right). Basemap tiles are provided by OpenStreetMap contributors and CARTO.

## Deployment (Render)

The application exposes the Dash WSGI server as `server` in `app.py`. Start command for Gunicorn / Render:

```bash
gunicorn app:server
```

All database and GeoJSON paths are resolved relative to the application directory so the project runs cleanly on both Windows and Linux environments.

## AI-Use Disclosure

AI tools were used as coding, visualization, and documentation assistants during development. Team members reviewed, tested, and verified the database design, scoring logic, visualizations, and final application.
