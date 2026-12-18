from contextlib import closing
import json
from pathlib import Path
import sqlite3

from dash import Dash, Input, Output, ctx, dcc, html, no_update
import plotly.graph_objects as go

DB_PATH = Path(__file__).resolve().with_name("london_safety_3nf_final.db")
BOUNDARIES_PATH = Path(__file__).resolve().with_name("london_boroughs.geojson")
BOUNDARIES_SOURCE = "https://gis.london.gov.uk/arcgis/rest/services/apps/planning_data_map_02/MapServer/301"


def load_neighborhood_scores():
    with closing(sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return {
            row["neighborhood_name"]: row
            for row in db.execute("""
                SELECT neighborhood_name, neighborhood_safety_score, crime_safety_score,
                       street_lighting_score, nighttime_walkability
                FROM v_neighborhood_map_summary
            """)
        }


def build_map(boundaries, scores, selected=None):
    borough_ids = {feature["properties"]["name"]: feature["id"]
                   for feature in boundaries["features"]}
    districts = [name for name in borough_ids if name in scores]
    boroughs_without_data = [name for name in borough_ids if name not in scores]
    figure = go.Figure(go.Choroplethmap(
        geojson=boundaries,
        locations=[borough_ids[name] for name in boroughs_without_data],
        text=boroughs_without_data, z=[0] * len(boroughs_without_data),
        zmin=0, zmax=1, colorscale=[[0, "#ced4da"], [1, "#ced4da"]],
        marker={
            "opacity": [0.45 if not selected or name == selected else 0.15
                        for name in boroughs_without_data],
            "line": {"color": "#f7f9fa", "width": 1},
        },
        showscale=False,
        hovertemplate="%{text}<br>No neighborhood safety score available<extra></extra>",
    ))
    if districts:
        figure.add_choroplethmap(
            geojson=boundaries,
            locations=[borough_ids[name] for name in districts], text=districts,
            z=[scores[name]["neighborhood_safety_score"] for name in districts],
            zmin=0, zmax=10,
            colorscale=[
                [0.0, "#e2d5ef"],
                [0.35, "#c4a8dc"],
                [0.7, "#9b74be"],
                [1.0, "#70449a"],
            ],
            marker={
                "opacity": [0.92 if not selected or name == selected else 0.15
                            for name in districts],
                "line": {"color": "#f7f9fa", "width": 1.5},
            },
            colorbar={"title": {"text": "Neighborhood<br>safety score"}, "dtick": 2},
            hovertemplate="%{text}<br>Neighborhood safety score %{z:.2f}/10<extra></extra>",
        )
    figure.update_layout(
        map={"style": "carto-positron", "center": {"lat": 51.50, "lon": -0.12}, "zoom": 8.8},
        uirevision="london-boroughs", height=480, margin={"l": 0, "r": 0, "t": 6, "b": 0}, clickmode="event",
    )
    return figure


def load_boundaries():
    boundaries = json.loads(BOUNDARIES_PATH.read_text(encoding="utf-8"))
    for borough_id, feature in enumerate(boundaries["features"], start=1):
        feature["id"] = borough_id
    return boundaries


def heatmap_section(style=None):
    return html.Section([
        html.H2("Geographical Safety Heatmap", style={"margin": "0 0 4px 0"}),
        html.P([
            html.Strong("Where should I stay? "),
            "Click a purple borough to filter the dashboard and view its 3 safety indicators (grey = no data).",
        ], style={"margin": "0 0 10px 0", "color": "#625b69", "fontSize": "0.9rem"}),
        dcc.Graph(id="safety-map", config={"displaylogo": False}),
        html.Div([
            html.Button(
                "Clear district selection",
                id="clear-map-district",
                style={
                    "backgroundColor": "#f3eef8",
                    "color": "#70449a",
                    "border": "1px solid #70449a",
                    "borderRadius": "8px",
                    "padding": "5px 12px",
                    "fontSize": "0.84rem",
                    "fontWeight": "600",
                    "cursor": "pointer",
                },
            ),
            html.Span([
                "Boundaries: ",
                html.A("GLA", href=BOUNDARIES_SOURCE),
                " (OGL · OS © Crown copyright).",
            ], style={"fontSize": "0.78rem", "color": "#6b7280"}),
        ], style={
            "display": "flex",
            "flexWrap": "wrap",
            "justifyContent": "space-between",
            "alignItems": "center",
            "gap": "8px",
            "marginTop": "8px",
        }),
        html.Div(id="borough-details"),
    ], style=style)


def register_heatmap(app, boundaries):
    scores = load_neighborhood_scores()
    borough_names = {str(feature["id"]): feature["properties"]["name"]
                     for feature in boundaries["features"]}

    @app.callback(
        Output("district", "value", allow_duplicate=True),
        Output("safety-map", "clickData"),
        Input("safety-map", "clickData"),
        Input("clear-map-district", "n_clicks"),
        prevent_initial_call=True,
    )
    def select_borough(click, _clear):
        if ctx.triggered_id == "clear-map-district":
            return "__all__", None
        if not click or not click.get("points"):
            return no_update, no_update
        district = borough_names.get(str(click["points"][0].get("location")))
        if district is None or district not in scores:
            return no_update, None
        return district, None

    @app.callback(
        Output("safety-map", "figure"),
        Output("borough-details", "children"),
        Input("district", "value"),
    )
    def update_heatmap(district):
        selected = None if district == "__all__" else district
        figure = build_map(boundaries, scores, selected)
        if not selected:
            return figure, html.P("Select a borough to see its safety indicators.")

        row = scores.get(selected)
        indicators = (
            ("Crime safety", "crime_safety_score"),
            ("Street lighting", "street_lighting_score"),
            ("Nighttime walkability", "nighttime_walkability"),
        )
        items = [
            html.Li(f"{label}: {row[column]:.2f}/10" if row is not None
                    else f"{label}: No data")
            for label, column in indicators
        ]
        return figure, html.Section([
            html.H3(f"{selected} · Neighborhood safety indicators"),
            html.Ul(items),
        ])


def create_app():
    app = Dash(__name__, title="London Neighborhood Safety")
    boundaries = load_boundaries()
    districts = sorted(feature["properties"]["name"] for feature in boundaries["features"])
    app.layout = html.Main([
        html.Label("Neighborhood / District", htmlFor="district"),
        dcc.Dropdown(
            id="district", value="__all__", clearable=False,
            options=[{"label": "All districts", "value": "__all__"}]
            + [{"label": name, "value": name} for name in districts],
        ),
        heatmap_section(),
    ], style={"maxWidth": "1100px", "margin": "2rem auto", "padding": "0 1rem",
              "fontFamily": "system-ui"})
    register_heatmap(app, boundaries)
    return app


if __name__ == "__main__":
    create_app().run(port=8052)
