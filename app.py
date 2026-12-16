
from pathlib import Path
import sqlite3
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import math
from dash import Dash, dcc, html, dash_table, Input, Output, State, ctx, no_update

from facility_safety_score import (
    load_data as load_facility_data,
    default_priorities,
    calculate_scores,
    matching_mask
)

from price_safetyscore_scatterplot import (
    create_scatterplot,
    scatter_layout
)

from safety_score_calculation_description import (
    create_safetyscore_formula_description
)

from Team3_safety_score_analysis import heatmap_section, load_boundaries, register_heatmap
from seasonal_trend import (
    build_seasonal_section,
    load_filter_metadata,
    register_seasonal_callbacks,
)

# Keep the database and this Python file in the same folder.
DB = Path(__file__).resolve().with_name(
    'female_solo_travel_safety_v2.db'
)
SEASONAL_DB = "london_safety_3nf_final.db"

PURPLE = '#70449a'

PANEL = {
    'backgroundColor': 'white',
    'border': '1px solid #e2dce8',
    'borderRadius': '10px',
    'padding': '20px',
    'minWidth': 0,
    'boxSizing': 'border-box',
    'height': 'auto',
    'overflow': 'hidden'
}


def load_data():
    with sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True) as conn:
        df = pd.read_sql_query("""
            SELECT s.*, s.neighborhood AS district, a.room_type,
                   s.host_confirmed_count + s.host_claimed_count
                       AS facility_count,
                   (SELECT COUNT(*)
                    FROM AccommodationFactor AS af
                    JOIN AccommodationSafetyFactor AS f USING(factor_id)
                    WHERE af.accommodation_id = s.accommodation_id
                    AND f.factor_type = 'CONCERN') AS concern_count,
                   (SELECT COUNT(*)
                    FROM Review AS r
                    WHERE r.accommodation_id = s.accommodation_id)
                       AS review_count
            FROM AccommodationSafetyScore s
            JOIN Accommodation a USING(accommodation_id)
        """, conn)

    return df


def filter_data(df, budget, district, safety, distance):
    mask = (
        (df.nightly_price <= budget)
        & (df.safety_score >= safety)
        & (df.distance_to_tube_m <= distance)
    )

    if district != '__all__':
        mask &= df.district.eq(district)

    return df.loc[mask].sort_values(
        'safety_score',
        ascending=False,
        kind='stable'
    )


def make_figure(df, max_budget, min_score, district, distance):
    df = df.copy()

    df['match'] = 'Outside filters'

    matched = filter_data(
        df, max_budget, district, min_score, distance
    )

    df.loc[matched.index, 'match'] = 'Meets all filters'

    fig = px.scatter(
        df,
        x='nightly_price',
        y='safety_score',
        color='match',
        hover_name='listing_name',
        hover_data={
            'district': True,
            'room_type': True,
            'nightly_price': ':.2f',
            'safety_score': ':.1f',
            'data_coverage': ':.1f',
            'nearest_tube_station': True,
            'distance_to_tube_m': True,
            'facility_count': True,
            'concern_count': True,
            'review_count': True,
            'match': False
        },
        labels={
            'nightly_price': 'Nightly price (£)',
            'safety_score': 'Safety score (0–10)',
            'data_coverage': 'Data coverage (%)',
            'district': 'District',
            'room_type': 'Room type',
            'nearest_tube_station': 'Nearest Tube station',
            'distance_to_tube_m': 'Station distance (m)',
            'facility_count': 'Documented facilities',
            'concern_count': 'Recorded concern entries',
            'review_count': 'Reviews',
            'match': 'Threshold status'
        },
        color_discrete_map={
            'Meets all filters': PURPLE,
            'Outside filters': '#a4a4ae'
        },
        category_orders={
            'match': ['Meets all filters', 'Outside filters']
        },
        title=None
    )

    fig.update_traces(
        marker=dict(size=11, line=dict(width=1, color='white'))
    )

    fig.add_shape(
        type='rect',
        x0=0,
        x1=max_budget,
        y0=min_score,
        y1=10,
        fillcolor=PURPLE,
        opacity=.09,
        line_width=0,
        layer='below'
    )

    fig.add_vline(
        x=max_budget,
        line_dash='dash',
        line_color=PURPLE
    )

    fig.add_hline(
        y=min_score,
        line_dash='dash',
        line_color=PURPLE
    )

    fig.update_layout(
        template='plotly_white',
        autosize=True,
        margin=dict(l=65, r=20, t=75, b=65),
        legend=dict(
            orientation='h',
            y=1.02,
            x=0,
            title_text=''
        ),
        xaxis_range=[
            0,
            max(
                230,
                float(df['nightly_price'].max()) + 10,
                max_budget + 10
            )
        ],
        yaxis_range=[0, 10.5],
        yaxis=dict(dtick=1)
    )

    return fig


# Shortlist comparison: latest facility evidence plus review-reported concerns.
FACILITY_STATUS_LABELS = {
    "HOST_CONFIRMED": "Confirmed by host",
    "HOST_CLAIMED": "Claimed by host",
    "REPORTED_ABSENT": "Reported absent",
    "UNKNOWN": "Unknown / no record",
}
FACILITY_STATUS_CODES = {
    "UNKNOWN": 0,
    "REPORTED_ABSENT": 1,
    "HOST_CLAIMED": 2,
    "HOST_CONFIRMED": 3,
}
FACILITY_STATUS_COLORS = {
    "UNKNOWN": "#c9cbd3",
    "REPORTED_ABSENT": "#d86a68",
    "HOST_CLAIMED": "#efc46c",
    "HOST_CONFIRMED": "#70ad91",
}


def make_shortlist_safety_figure(accommodation_ids):
    """Compare the latest status of every defined safety facility for <=3 listings."""
    if not accommodation_ids:
        fig = go.Figure()
        fig.add_annotation(
            text="Select one to three matching accommodations to compare their safety facilities.",
            x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(size=14, color="#666")
        )
        fig.update_layout(template="plotly_white", height=480)
        return fig

    if len(accommodation_ids) > 3:
        fig = go.Figure()
        fig.add_annotation(
            text="Please select no more than three accommodations.",
            x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(size=15, color="#70449a")
        )
        fig.update_layout(template="plotly_white", height=480)
        return fig

    ids = [int(value) for value in accommodation_ids]
    placeholders = ",".join("?" for _ in ids)
    sql = f"""
        WITH ranked AS (
            SELECT
                af.accommodation_id,
                af.factor_id,
                af.evidence_status,
                af.source_type,
                af.recorded_date,
                ROW_NUMBER() OVER (
                    PARTITION BY af.accommodation_id, af.factor_id
                    ORDER BY af.recorded_date DESC, af.accommodation_factor_id DESC
                ) AS rn
            FROM AccommodationFactor AS af
            JOIN AccommodationSafetyFactor AS f USING (factor_id)
            WHERE f.factor_type = 'FACILITY'
              AND af.accommodation_id IN ({placeholders})
        )
        SELECT
            a.accommodation_id,
            a.listing_name,
            f.factor_id,
            f.factor_name,
            f.category,
            COALESCE(r.evidence_status, 'UNKNOWN') AS evidence_status,
            COALESCE(r.source_type, 'NO RECORD') AS source_type,
            r.recorded_date
        FROM Accommodation AS a
        CROSS JOIN AccommodationSafetyFactor AS f
        LEFT JOIN ranked AS r
          ON r.accommodation_id = a.accommodation_id
         AND r.factor_id = f.factor_id
         AND r.rn = 1
        WHERE a.accommodation_id IN ({placeholders})
          AND f.factor_type = 'FACILITY'
        ORDER BY
            CASE f.category
                WHEN 'ACCESS' THEN 1
                WHEN 'FIRE_SAFETY' THEN 2
                WHEN 'LIGHTING' THEN 3
                ELSE 4
            END,
            f.factor_name,
            a.accommodation_id
    """
    params = ids + ids
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as conn:
        evidence = pd.read_sql_query(sql, conn, params=params)

    # Keep factor ordering consistent across all selected accommodations.
    factor_rows = evidence.drop_duplicates("factor_id").sort_values(
        ["category", "factor_name"], kind="stable"
    )
    listing_names = (
        evidence[["accommodation_id", "listing_name"]]
        .drop_duplicates()
        .set_index("accommodation_id")["listing_name"]
        .to_dict()
    )

    z_values, hover_data, cell_text = [], [], []
    x_labels = [listing_names[item] for item in ids]
    y_labels = [
        f"{row.category.replace('_', ' ').title()} — {row.factor_name}"
        for row in factor_rows.itertuples()
    ]

    for factor in factor_rows.itertuples():
        z_row, hover_row, text_row = [], [], []
        for accommodation_id in ids:
            matches = evidence[
                (evidence.accommodation_id == accommodation_id)
                & (evidence.factor_id == factor.factor_id)
            ]
            record = matches.iloc[0]
            status = record.evidence_status
            if status not in FACILITY_STATUS_CODES:
                status = "UNKNOWN"

            z_row.append(FACILITY_STATUS_CODES[status])
            hover_row.append([
                FACILITY_STATUS_LABELS[status],
                record.source_type,
                record.recorded_date or "No dated record",
                record.category.replace("_", " ").title(),
            ])
            text_row.append({
                "UNKNOWN": "?",
                "REPORTED_ABSENT": "Absent",
                "HOST_CLAIMED": "Claimed",
                "HOST_CONFIRMED": "Confirmed",
            }[status])

        z_values.append(z_row)
        hover_data.append(hover_row)
        cell_text.append(text_row)

    # Discrete color bands: statuses are categories, not a numerical safety scale.
    colorscale = [
        [0.00, FACILITY_STATUS_COLORS["UNKNOWN"]],
        [0.2499, FACILITY_STATUS_COLORS["UNKNOWN"]],
        [0.25, FACILITY_STATUS_COLORS["REPORTED_ABSENT"]],
        [0.4999, FACILITY_STATUS_COLORS["REPORTED_ABSENT"]],
        [0.50, FACILITY_STATUS_COLORS["HOST_CLAIMED"]],
        [0.7499, FACILITY_STATUS_COLORS["HOST_CLAIMED"]],
        [0.75, FACILITY_STATUS_COLORS["HOST_CONFIRMED"]],
        [1.00, FACILITY_STATUS_COLORS["HOST_CONFIRMED"]],
    ]

    fig = go.Figure(
        data=go.Heatmap(
            z=z_values,
            x=x_labels,
            y=y_labels,
            customdata=hover_data,
            text=cell_text,
            texttemplate="%{text}",
            textfont=dict(size=11, color="#292431"),
            colorscale=colorscale,
            zmin=-0.5,
            zmax=3.5,
            colorbar=dict(
                title="Evidence status",
                tickmode="array",
                tickvals=[0, 1, 2, 3],
                ticktext=["Unknown", "Absent", "Claimed", "Confirmed"],
                len=0.82,
            ),
            hovertemplate=(
                "<b>%{x}</b><br>"
                "Facility: %{y}<br>"
                "Status: %{customdata[0]}<br>"
                "Source: %{customdata[1]}<br>"
                "Latest record: %{customdata[2]}<br>"
                "Category: %{customdata[3]}"
                "<extra></extra>"
            ),
            xgap=3,
            ygap=3,
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=max(460, 34 * len(y_labels) + 120),
        margin=dict(l=230, r=55, t=25, b=95),
        xaxis=dict(side="top", tickangle=-12, automargin=True),
        yaxis=dict(autorange="reversed", automargin=True),
        font=dict(color="#302b36"),
    )
    return fig


def get_shortlist_concerns(accommodation_ids):
    """Count distinct synthetic guest reviews mentioning each concern factor."""
    if not accommodation_ids:
        return []

    if len(accommodation_ids) > 3:
        return []

    ids = [int(value) for value in accommodation_ids]
    placeholders = ",".join("?" for _ in ids)
    sql = f"""
        SELECT
            a.listing_name,
            f.factor_name,
            f.category,
            COUNT(DISTINCT af.review_id) AS review_mentions,
            MIN(af.recorded_date) AS first_mention,
            MAX(af.recorded_date) AS latest_mention
        FROM AccommodationFactor AS af
        JOIN Accommodation AS a USING (accommodation_id)
        JOIN AccommodationSafetyFactor AS f USING (factor_id)
        WHERE af.accommodation_id IN ({placeholders})
          AND f.factor_type = 'CONCERN'
          AND af.source_type = 'REVIEW'
          AND af.evidence_status = 'REPORTED'
        GROUP BY a.listing_name, f.factor_name, f.category
        ORDER BY a.listing_name, review_mentions DESC, f.factor_name
    """
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as conn:
        records = pd.read_sql_query(sql, conn, params=ids)
    return records.to_dict("records")


# One shared data source and one set of controls for every view.
df = load_data()
seasonal_meta = load_filter_metadata(SEASONAL_DB)
facility_data = load_facility_data()

price_max = max(
    300,
    math.ceil(df.nightly_price.max() / 10) * 10,
    math.ceil(seasonal_meta['max_price'] / 10) * 10,
)

distance_max = max(
    3200,
    math.ceil(df.distance_to_tube_m.max() / 100) * 100,
)

DEFAULT_AREA_SAFETY = 0
DEFAULT_PRIORITY_FACTORS = seasonal_meta['default_top5_ids']
DEFAULTS = (price_max, '__all__', 0, distance_max)


def get_personalized_data(priorities):
    # Calculate facility safety scores based on the selected priorities.
    scored = calculate_scores(facility_data, priorities)

    # Keep column names compatible with the existing dashboard.
    scored = scored.assign(
        district=scored['neighborhood_name'],
        safety_score=scored['facility_safety_score'],
        data_coverage=scored['evidence_coverage_pct'],
        nearest_tube_station=scored['station_name'],
        distance_to_tube_m=scored['distance_to_station_m']
    )

    return scored





borough_boundaries = load_boundaries()
all_district_options = sorted(
    set(df.district.dropna().unique())
    | set(seasonal_meta['boroughs'])
    | {feature['properties']['name'] for feature in borough_boundaries['features']}
)
priority_slot_options = [
    {'label': row['factor_name'], 'value': int(row['factor_id'])}
    for _, row in seasonal_meta['facilities_df'].iterrows()
]
priority_weight_lookup = dict(
    zip(
        seasonal_meta['weights_df']['priority_rank'].astype(int),
        seasonal_meta['weights_df']['weight_value'].astype(float),
    )
)


def priority_rank_slot(rank, default_fid):
    """Render one ranked Top-5 dropdown slot (#1 · 30% .. #5 · 10%)."""
    pct = round(priority_weight_lookup.get(rank, 0.10) * 100)
    return html.Div(
        [
            html.Div(
                [
                    html.Span(
                        f'#{rank} · {pct}%',
                        style={
                            'backgroundColor': '#f3eef8',
                            'color': PURPLE,
                            'border': '1px solid #dfd5ec',
                            'borderRadius': '999px',
                            'padding': '1px 8px',
                            'fontSize': '0.75rem',
                            'fontWeight': '700',
                        }
                    ),
                ],
                style={'marginBottom': '6px'}
            ),
            dcc.Dropdown(
                id=f'priority-rank-{rank}',
                options=priority_slot_options,
                value=int(default_fid),
                clearable=False,
                searchable=False,
                style={'fontSize': '0.86rem'},
            ),
        ],
        style={'minWidth': 0}
    )

initial_matches = filter_data(df, *DEFAULTS)
initial_shortlist = (
    initial_matches.sort_values(
        ['safety_score', 'data_coverage'],
        ascending=[False, False],
        kind='stable'
    ).head(3)['accommodation_id'].astype(int).tolist()
)

app = Dash(__name__)
server = app.server

app.title = 'London Solo Female Travel Safety Dashboard'


def control(label, component):
    return html.Div(
        [
            html.Label(
                label,
                style={
                    'display': 'block',
                    'fontSize': '0.9rem',
                    'fontWeight': '600',
                    'color': '#3b3344',
                    'marginBottom': '8px',
                }
            ),
            component
        ],
        style={
            'minWidth': 0,
            'padding': '6px 8px',
            'display': 'flex',
            'flexDirection': 'column',
            'justifyContent': 'space-between',
        }
    )


app.layout = html.Main(
    [
        html.H1(
            app.title,
            style={
                'textAlign': 'center',
                'color': PURPLE
            }
        ),

        html.P(
            'Explore and compare accommodations in London based on '
            'your budget, safety preferences, location and access '
            'to public transport.'
        ),

        html.Div(
            [
                create_safetyscore_formula_description(),
            ],
            style={
                **PANEL,
                'backgroundColor': '#f3eef8'
            }
        ),

        # Shared filters
        html.Section(
            [
                html.Div(
                    [
                        html.H2('Shared Filters', style={'margin': 0}),
                        html.Div(
                            [
                                html.Div(
                                    [
                                        html.Label(
                                            'Neighborhood / District',
                                            style={
                                                'fontSize': '0.84rem',
                                                'fontWeight': '600',
                                                'color': '#3b3344',
                                                'whiteSpace': 'nowrap',
                                            }
                                        ),
                                        html.Div(
                                            dcc.Dropdown(
                                                options=[
                                                    {
                                                        'label': 'All districts',
                                                        'value': '__all__'
                                                    }
                                                ] + [
                                                    {'label': x, 'value': x}
                                                    for x in all_district_options
                                                ],
                                                value=DEFAULTS[1],
                                                clearable=False,
                                                id='district'
                                            ),
                                            style={'width': '220px'}
                                        ),
                                    ],
                                    style={
                                        'display': 'inline-flex',
                                        'alignItems': 'center',
                                        'gap': '10px',
                                    }
                                ),
                                html.Button(
                                    'Reset filters',
                                    id='reset',
                                    n_clicks=0,
                                    style={
                                        'backgroundColor': '#f3eef8',
                                        'color': PURPLE,
                                        'border': f'1px solid {PURPLE}',
                                        'borderRadius': '8px',
                                        'padding': '7px 14px',
                                        'fontWeight': '600',
                                        'cursor': 'pointer',
                                        'whiteSpace': 'nowrap',
                                    }
                                ),
                            ],
                            style={
                                'display': 'flex',
                                'flexWrap': 'wrap',
                                'alignItems': 'center',
                                'gap': '12px',
                            }
                        ),
                    ],
                    style={
                        'display': 'flex',
                        'flexWrap': 'wrap',
                        'justifyContent': 'space-between',
                        'alignItems': 'center',
                        'gap': '12px',
                        'marginBottom': '14px',
                    }
                ),

                # Row 1: Top 5 Priority Safety Facilities (5 equal ranked dropdown slots)
                html.Div(
                    [
                        html.Label(
                            'Top 5 priority safety facilities '
                            '(pick any rank directly — selecting an existing item swaps positions)',
                            style={
                                'display': 'block',
                                'fontSize': '0.9rem',
                                'fontWeight': '600',
                                'color': '#3b3344',
                                'marginBottom': '8px',
                            }
                        ),
                        dcc.Store(
                            id='priority-factors',
                            data=DEFAULT_PRIORITY_FACTORS,
                        ),
                        html.Div(
                            [
                                priority_rank_slot(rank, DEFAULT_PRIORITY_FACTORS[rank - 1])
                                for rank in range(1, 6)
                            ],
                            style={
                                'display': 'grid',
                                'gridTemplateColumns':
                                    'repeat(auto-fit, minmax(min(100%, 200px), 1fr))',
                                'gap': '10px',
                            }
                        ),
                    ],
                    style={'padding': '4px 8px 14px 8px'}
                ),

                # Row 2: 4 Numeric Sliders (Budget, Facility Safety, Neighborhood Safety, Tube Distance)
                html.Div(
                    [
                        control(
                            'Maximum budget (£/night)',
                            dcc.Slider(
                                0,
                                price_max,
                                5,
                                value=DEFAULTS[0],
                                id='budget',
                                marks={
                                    0: '£0',
                                    100: '£100',
                                    200: '£200',
                                    price_max: f'£{price_max}',
                                },
                                tooltip={'placement': 'bottom', 'always_visible': False}
                            )
                        ),

                        control(
                            'Minimum facility safety score (0–10)',
                            dcc.Slider(
                                0,
                                10,
                                0.5,
                                value=DEFAULTS[2],
                                id='safety',
                                marks={0: '0', 2.5: '2.5', 5: '5', 7.5: '7.5', 10: '10'},
                                tooltip={'placement': 'bottom', 'always_visible': False}
                            )
                        ),

                        control(
                            'Minimum neighborhood safety score (0–10)',
                            dcc.Slider(
                                0,
                                10,
                                0.5,
                                value=DEFAULT_AREA_SAFETY,
                                id='area-safety',
                                marks={0: '0', 2.5: '2.5', 5: '5', 7.5: '7.5', 10: '10'},
                                tooltip={'placement': 'bottom', 'always_visible': False}
                            )
                        ),

                        control(
                            'Maximum distance to Tube station (m)',
                            dcc.Slider(
                                0,
                                distance_max,
                                50,
                                value=DEFAULTS[3],
                                id='distance',
                                marks={
                                    0: '0m',
                                    500: '500m',
                                    1000: '1km',
                                    2000: '2km',
                                    distance_max: 'All',
                                },
                                tooltip={'placement': 'bottom', 'always_visible': False}
                            )
                        )
                    ],
                    style={
                        'display': 'grid',
                        'gridTemplateColumns':
                            'repeat(auto-fit, minmax(min(100%, 240px), 1fr))',
                        'gap': '16px',
                        'paddingBottom': '8px',
                    }
                ),
            ],
            style={**PANEL, 'overflow': 'visible'}
        ),

        # Matching accommodation table
        html.Section(
            [
                html.H2('Matching Accommodation Listing'),

                html.P(
                    id='listing-match-count',
                    style={
                        'color': PURPLE,
                        'fontWeight': 'bold'
                    }
                ),

                html.P(
                    'Click column headers to sort ascending or descending.'
                ),

                dash_table.DataTable(
                    id='matching-listing',

                    columns=[
                        {'name': label, 'id': key, 'type': typ}
                        for label, key, typ in [
                            ('Accommodation', 'listing_name', 'text'),
                            ('District', 'district', 'text'),
                            ('Price/night (£)', 'nightly_price', 'numeric'),
                            ('Safety Score (0–10)', 'safety_score', 'numeric'),
                            ('Nearest Tube Station', 'nearest_tube_station', 'text'),
                            ('Distance (m)', 'distance_to_tube_m', 'numeric')
                        ]
                    ],

                    sort_action='native',
                    sort_mode='single',

                    sort_by=[
                        {
                            'column_id': 'safety_score',
                            'direction': 'desc'
                        }
                    ],

                    page_action='native',
                    page_size=10,
                    page_current=0,

                    style_table={'overflowX': 'auto'},

                    style_header={
                        'backgroundColor': PURPLE,
                        'color': 'white',
                        'fontWeight': 'bold'
                    },

                    style_cell={
                        'padding': '10px',
                        'textAlign': 'left',
                        'whiteSpace': 'normal',
                        'height': 'auto',
                        'minWidth': '90px'
                    },

                    style_data_conditional=[
                        {
                            'if': {'row_index': 'odd'},
                            'backgroundColor': '#f7f4fa'
                        }
                    ]
                ),

                html.P(id='empty-message')
            ],
            style=PANEL
        ),

        # Dashboard visualizations
        html.Div(
            [
            html.Div(
                [
                    scatter_layout()
                ],
                style=PANEL
            ),

                heatmap_section(PANEL),

                html.Div(
                    build_seasonal_section(db_path=SEASONAL_DB),
                    style={'gridColumn': '1 / -1', 'minWidth': 0}
                ),

                html.Section(
                    [
                        html.H2('Shortlisted Accommodation Safety Comparison'),
                        html.P(
                            'Select up to three matching accommodations to compare '
                            'the latest recorded status of each safety facility.'
                        ),
                        dcc.Dropdown(
                            id='shortlist-accommodations',
                            options=[
                                {
                                    'label': (
                                        f"{row.listing_name} — {row.district} "
                                        f"(£{row.nightly_price:.2f}/night)"
                                    ),
                                    'value': int(row.accommodation_id)
                                }
                                for row in initial_matches.itertuples()
                            ],
                            value=initial_shortlist,
                            multi=True,
                            placeholder='Choose up to three accommodations',
                            clearable=True
                        ),
                        html.H3('Guest-review-reported concerns'),
                        html.P(
                            'These counts show distinct synthetic guest reviews mentioning each concern. '
                            'They are not verified incidents and are not included in the facility Safety Score.',
                            style={'fontSize': '0.92rem', 'color': '#625b69'}
                        ),
                        dash_table.DataTable(
                            id='shortlist-concern-table',
                            columns=[
                                {'name': 'Accommodation', 'id': 'listing_name'},
                                {'name': 'Concern mentioned in review', 'id': 'factor_name'},
                                {'name': 'Category', 'id': 'category'},
                                {'name': 'Distinct reviews', 'id': 'review_mentions', 'type': 'numeric'},
                                {'name': 'First mention', 'id': 'first_mention'},
                                {'name': 'Latest mention', 'id': 'latest_mention'},
                            ],
                            data=get_shortlist_concerns(initial_shortlist),
                            page_action='native',
                            page_size=8,
                            style_table={'overflowX': 'auto'},
                            style_header={
                                'backgroundColor': PURPLE,
                                'color': 'white',
                                'fontWeight': 'bold'
                            },
                            style_cell={
                                'padding': '9px',
                                'textAlign': 'left',
                                'whiteSpace': 'normal',
                                'height': 'auto',
                                'minWidth': '100px'
                            },
                            style_data_conditional=[
                                {
                                    'if': {'row_index': 'odd'},
                                    'backgroundColor': '#f7f4fa'
                                }
                            ]
                        ),
                        html.P(
                            id='shortlist-empty-concerns',
                            style={'color': '#625b69'}
                        ),
                        html.Hr(),
                        html.H3('Safety facility evidence by accommodation'),
                        html.P(
                            'Status colors are categorical evidence labels, not a separate safety score. '
                            'Unknown means no recorded evidence, not that a facility is absent.',
                            style={'fontSize': '0.92rem', 'color': '#625b69'}
                        ),
                        dcc.Graph(
                            id='safety-factor-heatmap',
                            figure=make_shortlist_safety_figure(initial_shortlist),
                            responsive=True,
                            style={'width': '100%', 'minWidth': 0, 'height': '500px'},
                            config={'displaylogo': False, 'responsive': True}
                        )
                    ],
                    style={**PANEL, 'gridColumn': '1 / -1', 'overflow': 'visible'}
                )
            ],
            style={
                'display': 'grid',
                'gridTemplateColumns':
                    'repeat(auto-fit, minmax(min(100%, 480px), 1fr))',
                'gap': '20px',
                'alignItems': 'stretch',
                'gridAutoRows': 'auto'
            }
        ),

        dcc.Store(id='shared-matches')
    ],

    style={
        'maxWidth': '1400px',
        'margin': 'auto',
        'padding': '24px',
        'fontFamily': 'Arial, sans-serif',
        'backgroundColor': '#faf8fc',
        'display': 'grid',
        'gap': '20px',
        'color': '#302b36'
    }
)


# Update all visualizations using the same filter conditions.
@app.callback(
    Output('matching-listing', 'data'),
    Output('listing-match-count', 'children'),
    Output('empty-message', 'children'),
    Output('matching-listing', 'page_current'),
    Output('price-safety-scatter', 'figure'),
    Output('scatter-count', 'children'),
    Output('shared-matches', 'data'),

    Input('budget', 'value'),
    Input('district', 'value'),
    Input('safety', 'value'),
    Input('distance', 'value'),
    Input('area-safety', 'value'),
    Input('priority-factors', 'data')
)

def update_dashboard(
    budget, district, safety, distance,
    area_safety, priorities
):
    # Recalculate facility safety scores using the selected priorities.
    scored = get_personalized_data(
        priorities or DEFAULT_PRIORITY_FACTORS
    )

    # Convert the selected district name into neighborhood IDs.
    if district == '__all__':
        neighborhoods = None
    else:
        neighborhoods = scored.loc[
            scored['neighborhood_name'].eq(district),
            'neighborhood_id'
        ].unique().tolist()

    # The maximum slider position represents no distance limit.
    max_distance = None if distance == distance_max else distance

    # Apply all five shared filter conditions.
    mask = matching_mask(
        scored,
        neighborhoods,
        budget,
        safety,
        area_safety,
        max_distance
    )

    matched = scored.loc[mask].sort_values(
        'facility_safety_score',
        ascending=False,
        kind='stable'
    )

    # Prepare records for the matching accommodation table.
    columns = [
        'listing_name',
        'district',
        'nightly_price',
        'safety_score',
        'nearest_tube_station',
        'distance_to_tube_m'
    ]

    records = (
        matched[columns]
        .astype(object)
        .where(pd.notna(matched[columns]), None)
        .to_dict('records')
    )

    count = (
        f'{len(matched)} / {len(scored)} '
        'accommodations meet all filters'
    )

    message = (
        'No matching accommodations. Try relaxing your filters.'
        if matched.empty else ''
    )

    # Generate the scatterplot using the same filter conditions.
    scatter_fig, scatter_count = create_scatterplot(
        scored,
        budget,
        neighborhoods,
        safety,
        area_safety,
        max_distance
    )

    # Share matching accommodation IDs with other visualizations.
    shared_data = {
        'accommodation_ids': matched.accommodation_id.tolist(),
        'budget': budget,
        'district': district,
        'safety': safety,
        'distance': distance,
        'area_safety': area_safety,
        'priorities': priorities or DEFAULT_PRIORITY_FACTORS
    }

    return (
        records,
        count,
        message,
        0,
        scatter_fig,
        scatter_count,
        shared_data
    )



# Reset all shared filters.
@app.callback(
    Output('budget', 'value'),
    Output('district', 'value'),
    Output('safety', 'value'),
    Output('distance', 'value'),
    Output('area-safety', 'value'),

    Input('reset', 'n_clicks'),

    prevent_initial_call=True
)
def reset_filters(n):
    return (*DEFAULTS, DEFAULT_AREA_SAFETY)


# Sync the 5 ranked priority dropdowns with automatic swap on duplicate selection.
@app.callback(
    Output('priority-rank-1', 'value'),
    Output('priority-rank-2', 'value'),
    Output('priority-rank-3', 'value'),
    Output('priority-rank-4', 'value'),
    Output('priority-rank-5', 'value'),
    Output('priority-factors', 'data'),
    Input('priority-rank-1', 'value'),
    Input('priority-rank-2', 'value'),
    Input('priority-rank-3', 'value'),
    Input('priority-rank-4', 'value'),
    Input('priority-rank-5', 'value'),
    Input('reset', 'n_clicks'),
    State('priority-factors', 'data'),
    prevent_initial_call=True,
)
def sync_priority_slots(r1, r2, r3, r4, r5, _reset_clicks, prev_order):
    tid = ctx.triggered_id
    if tid == 'reset':
        res = list(DEFAULT_PRIORITY_FACTORS)
        return (*res, res)

    prev = [int(x) for x in (prev_order or DEFAULT_PRIORITY_FACTORS)][:5]
    raw_vals = [r1, r2, r3, r4, r5]
    new_vals = [int(v) if v is not None else prev[i] for i, v in enumerate(raw_vals)]

    slot_map = {f'priority-rank-{i + 1}': i for i in range(5)}
    changed_idx = slot_map.get(tid)
    if changed_idx is None:
        return (*[no_update] * 5, no_update)

    chosen = new_vals[changed_idx]
    old_val = prev[changed_idx]
    updated = list(prev)
    if chosen in updated and updated.index(chosen) != changed_idx:
        other_idx = updated.index(chosen)
        updated[other_idx] = old_val
    updated[changed_idx] = chosen

    outs = [
        updated[i] if updated[i] != new_vals[i] else no_update
        for i in range(5)
    ]
    store_out = updated if updated != prev else no_update
    return (*outs, store_out)



# Keep shortlist choices aligned with the shared dashboard filters.
@app.callback(
    Output('shortlist-accommodations', 'options'),
    Output('shortlist-accommodations', 'value'),
    Input('budget', 'value'),
    Input('district', 'value'),
    Input('safety', 'value'),
    Input('distance', 'value'),
    State('shortlist-accommodations', 'value')
)
def update_shortlist_choices(budget, district, safety, distance, current_ids):
    matching = filter_data(df, budget, district, safety, distance)
    options = [
        {
            'label': (
                f"{row.listing_name} — {row.district} "
                f"(£{row.nightly_price:.2f}/night)"
            ),
            'value': int(row.accommodation_id)
        }
        for row in matching.itertuples()
    ]
    matching_ids = set(matching.accommodation_id.astype(int).tolist())
    retained = [
        int(value) for value in (current_ids or [])
        if int(value) in matching_ids
    ][:3]

    if not retained:
        retained = (
            matching.sort_values(
                ['safety_score', 'data_coverage'],
                ascending=[False, False],
                kind='stable'
            ).head(3)['accommodation_id'].astype(int).tolist()
        )
    return options, retained


@app.callback(
    Output('safety-factor-heatmap', 'figure'),
    Output('shortlist-concern-table', 'data'),
    Output('shortlist-empty-concerns', 'children'),
    Input('shortlist-accommodations', 'value')
)
def update_shortlist_comparison(selected_ids):
    selected_ids = selected_ids or []
    if len(selected_ids) > 3:
        return (
            make_shortlist_safety_figure(selected_ids),
            [],
            'Please select no more than three accommodations.'
        )

    concerns = get_shortlist_concerns(selected_ids)
    note = (
        'No review-reported concern factors were recorded for these selected '
        'accommodations in the available synthetic review data. This does not '
        'mean that no safety concerns exist.'
        if not concerns and selected_ids else ''
    )
    return (
        make_shortlist_safety_figure(selected_ids),
        concerns,
        note
    )


register_heatmap(app, borough_boundaries)

register_seasonal_callbacks(
    app,
    db_path=SEASONAL_DB,
    borough_input=("district", "value"),
    area_safety_input=("area-safety", "value"),
    facility_safety_input=("safety", "value"),
    budget_input=("budget", "value"),
    distance_input=("distance", "value"),
    priority_factors_input=("priority-factors", "data"),
    matched_badge_output=None,
    distance_unit="meters",
)

if __name__ == '__main__':
    app.run(debug=True)
