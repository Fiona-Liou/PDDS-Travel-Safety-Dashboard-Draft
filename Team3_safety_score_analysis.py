from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from statistics import mean

from dash import Dash, Input, Output, State, ctx, dcc, html
import plotly.graph_objects as go

DB_PATH = Path(__file__).resolve().with_name("female_solo_travel_safety_v2.db")
BOUNDARIES_PATH = Path(__file__).resolve().with_name("london_boroughs.geojson")
BOUNDARIES_SOURCE = "https://gis.london.gov.uk/arcgis/rest/services/apps/planning_data_map_02/MapServer/301"
EVIDENCE_LABELS = {
    "UNKNOWN": "Unknown",
    "REPORTED_ABSENT": "Reported absent",
    "HOST_CLAIMED": "Host-claimed",
    "HOST_CONFIRMED": "Host-confirmed",
}
SOURCE_LABELS = {"LISTING": "Property listing", "HOST_CONFIRMATION": "Host confirmation"}


def load_evidence():
    with closing(sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        accommodations = [dict(row) for row in db.execute("""
            SELECT accommodation_id, listing_name, neighborhood, nightly_price, safety_score,
                   host_confirmed_count, host_claimed_count, reported_absent_count,
                   unknown_count, data_coverage
            FROM AccommodationSafetyScore
            WHERE safety_score IS NOT NULL
            ORDER BY safety_score DESC, listing_name, accommodation_id
        """)]
        facilities = dict(db.execute("""
            SELECT factor_id, factor_name
            FROM AccommodationSafetyFactor
            WHERE factor_type = 'FACILITY'
            ORDER BY factor_id
        """).fetchall())
        # Match the latest-record rule used by the AccommodationSafetyScore view.
        evidence = {
            (row["accommodation_id"], row["factor_id"]): row
            for row in db.execute("""
                WITH latest AS (
                    SELECT af.accommodation_id, af.factor_id, af.evidence_status,
                           af.source_type, af.recorded_date,
                           ROW_NUMBER() OVER (
                               PARTITION BY af.accommodation_id, af.factor_id
                               ORDER BY af.recorded_date DESC, af.accommodation_factor_id DESC
                           ) AS rank
                    FROM AccommodationFactor AS af
                    JOIN AccommodationSafetyFactor AS f USING (factor_id)
                    WHERE f.factor_type = 'FACILITY'
                )
                SELECT * FROM latest WHERE rank = 1
            """)
        }
    return accommodations, facilities, evidence


def build_map(boundaries, groups, selected=()):
    districts = sorted(groups)
    borough_ids = {feature["properties"]["name"]: feature["id"]
                   for feature in boundaries["features"]}
    missing_boundaries = sorted(set(districts) - set(borough_ids))
    if missing_boundaries:
        raise ValueError(f'Missing borough boundaries for {", ".join(missing_boundaries)}')

    boroughs_without_data = [name for name in borough_ids if name not in groups]
    selected = set(selected)
    figure = go.Figure(go.Choroplethmap(
        geojson=boundaries,
        locations=[borough_ids[name] for name in boroughs_without_data],
        text=boroughs_without_data, z=[0] * len(boroughs_without_data),
        zmin=0, zmax=1, colorscale=[[0, "#ced4da"], [1, "#ced4da"]],
        marker={
            "opacity": [0.45 if not selected or name in selected else 0.15
                        for name in boroughs_without_data],
            "line": {"color": "#f7f9fa", "width": 1},
        },
        showscale=False,
        hovertemplate="%{text}<br>No matching scored accommodations<extra></extra>",
    ))
    if districts:
        scores = [mean(row["safety_score"] for row in groups[district]) for district in districts]
        figure.add_choroplethmap(
            geojson=boundaries,
            locations=[borough_ids[name] for name in districts], text=districts,
            z=scores, customdata=[len(groups[district]) for district in districts],
            zmin=0, zmax=10,
            colorscale=[
                [0.0, "#e2d5ef"],
                [0.35, "#c4a8dc"],
                [0.7, "#9b74be"],
                [1.0, "#70449a"],
            ],
            marker={
                "opacity": [0.92 if not selected or name in selected else 0.15
                            for name in districts],
                "line": {"color": "#f7f9fa", "width": 1.5},
            },
            colorbar={"title": {"text": "Mean evidence<br>score"}, "dtick": 2},
            hovertemplate="%{text}<br>Mean evidence score %{z:.1f}/10<br>N = %{customdata}<extra></extra>",
        )
    figure.update_layout(
        map={"style": "carto-positron", "center": {"lat": 51.50, "lon": -0.12}, "zoom": 8.8},
        uirevision="london-boroughs", height=570, margin={"l": 0, "r": 0, "t": 6, "b": 0}, clickmode="event",
    )
    return figure


def accommodation_details(row, facilities, evidence):
    accommodation_id = row["accommodation_id"]
    items = []
    for factor_id, name in facilities.items():
        record = evidence.get((accommodation_id, factor_id))
        if record:
            status = EVIDENCE_LABELS[record["evidence_status"]]
            source = SOURCE_LABELS[record["source_type"]]
            label = f'{status} ({source}, {record["recorded_date"]})'
        else:
            label = "Unknown (no evidence recorded)"
        items.append(html.Li([html.Strong(name), f" — {label}"]))
    return html.Details([
        html.Summary(
            f'{row["listing_name"]} · Score {row["safety_score"]:g} · '
            f'Coverage {row["data_coverage"]:g}% · £{row["nightly_price"]:.2f} per night'
        ),
        html.Ul(items),
    ])


def load_boundaries():
    boundaries = json.loads(BOUNDARIES_PATH.read_text(encoding="utf-8"))
    for borough_id, feature in enumerate(boundaries["features"], start=1):
        feature["id"] = borough_id
    return boundaries


def heatmap_section(style=None):
    return html.Section([
        html.H2("Heatmap"),
        html.P("Colours show the mean safety score of matching accommodations. "
               "Click a borough to view its listings and facility evidence."),
        dcc.Store(id="selected-boroughs", data=[]),
        dcc.Graph(id="safety-map", config={"displaylogo": False}),
        html.Button("Clear borough selection", id="clear-boroughs"),
        html.P([
            "Borough boundaries from the ",
            html.A("Greater London Authority", href=BOUNDARIES_SOURCE),
            " (Open Government Licence). Contains OS data © Crown copyright and database right.",
        ], style={"fontSize": "0.8rem"}),
        html.Div(id="borough-details"),
    ], style=style)


def register_heatmap(app, filter_input, matching_ids):
    rows, facilities, evidence = load_evidence()
    boundaries = load_boundaries()
    borough_names = {str(feature["id"]): feature["properties"]["name"]
                     for feature in boundaries["features"]}

    @app.callback(
        Output("selected-boroughs", "data"),
        Output("safety-map", "clickData"),
        Input("safety-map", "clickData"),
        Input("clear-boroughs", "n_clicks"),
        State("selected-boroughs", "data"),
        prevent_initial_call=True,
    )
    def select_borough(click, _clear, selected):
        if ctx.triggered_id == "clear-boroughs":
            return [], None
        if not click or not click.get("points"):
            return selected, None

        district = borough_names.get(str(click["points"][0].get("location")))
        selected = list(selected or [])
        if district in selected:
            selected.remove(district)
        elif district is not None:
            selected.append(district)
        return selected, None

    @app.callback(
        Output("safety-map", "figure"),
        Output("borough-details", "children"),
        filter_input,
        Input("selected-boroughs", "data"),
    )
    def update_heatmap(filters, selected):
        ids = matching_ids(filters, rows)
        selected = selected or []
        groups = defaultdict(list)
        for row in rows:
            if row["accommodation_id"] in ids:
                groups[row["neighborhood"]].append(row)

        figure = build_map(boundaries, groups, selected)
        if not groups:
            return figure, html.P("No scored accommodations match the current filters.")
        if not selected:
            return figure, html.P("Click a borough to view its listings.")

        sections = []
        for district in selected:
            listings = groups.get(district, [])
            if listings:
                average = mean(row["safety_score"] for row in listings)
                summary = (f"Mean evidence score {average:.1f}/10 (N = {len(listings)}). "
                           "Expand a listing to view evidence for each safety facility.")
            else:
                summary = "No matching scored accommodations in this borough."
            sections.append(html.Section([
                html.H3(district),
                html.P(summary),
                *[accommodation_details(row, facilities, evidence) for row in listings],
            ]))
        return figure, sections


def create_app():
    app = Dash(__name__, title="London Accommodation Safety Evidence")
    app.layout = html.Main([
        html.Label("Minimum safety evidence score (0–10)", htmlFor="minimum-score"),
        dcc.Slider(0, 10, 0.1, value=0, id="minimum-score"),
        heatmap_section(),
    ], style={"maxWidth": "1100px", "margin": "2rem auto", "padding": "0 1rem",
              "fontFamily": "system-ui"})
    register_heatmap(app, Input("minimum-score", "value"), lambda minimum, rows: {
        row["accommodation_id"] for row in rows if row["safety_score"] >= (minimum or 0)
    })
    return app


if __name__ == "__main__":
    create_app().run(port=8052)
