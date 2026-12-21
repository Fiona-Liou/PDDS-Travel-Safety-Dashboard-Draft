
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
    create_safetyscore_formula_description,
    create_dashboard_footer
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



def make_shortlist_safety_figure(accommodation_ids, priorities):
    """
    Compare the latest evidence for the five user-ranked facility priorities.
    Radar axes show evidence scores (0–10); weighted overall scores and evidence
    coverage are shown in the legend labels.
    """
    fig = go.Figure()

    if not accommodation_ids:
        fig.add_annotation(
            text="Select one to three matching accommodations to compare their facilities.",
            x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(size=14, color="#666")
        )
        fig.update_layout(template="plotly_white", height=520)
        return fig

    if len(accommodation_ids) > 3:
        fig.add_annotation(
            text="Please select no more than three accommodations.",
            x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(size=15, color=PURPLE)
        )
        fig.update_layout(template="plotly_white", height=520)
        return fig

    priorities = [int(value) for value in (priorities or DEFAULT_PRIORITY_FACTORS)]
    if len(priorities) != 5 or len(set(priorities)) != 5:
        fig.add_annotation(
            text="Please choose five different priority facilities above.",
            x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(size=14, color="#666")
        )
        fig.update_layout(template="plotly_white", height=520)
        return fig

    ids = [int(value) for value in accommodation_ids]
    listings, evidence, factors, weights = facility_data

    chosen_factors = (
        factors.loc[factors.factor_id.isin(priorities)]
        .set_index("factor_id")
        .reindex(priorities)
    )
    factor_names = chosen_factors.factor_name.tolist()

    # Rank positions determine the weights: 30%, 25%, 20%, 15%, and 10%.
    ranked = pd.DataFrame({
        "factor_id": priorities,
        "priority_rank": range(1, 6)
    }).merge(weights, on="priority_rank", validate="one_to_one")
    weight_by_factor = dict(zip(ranked.factor_id, ranked.weight_value))

    selected_evidence = evidence[
        evidence.factor_id.isin(priorities)
        & evidence.accommodation_id.isin(ids)
    ].copy()

    # Keep exactly one (latest) evidence row per selected facility/listing.
    # The database view already provides the latest facility evidence.
    status_labels = {
        "HOST_CONFIRMED": "Host confirmed",
        "HOST_CLAIMED": "Host claimed",
        "REPORTED_ABSENT": "Reported absent",
    }
    status_to_score = {
        "HOST_CONFIRMED": 10.0,
        "HOST_CLAIMED": 8.0,
        "REPORTED_ABSENT": 0.0,
    }

    score_table = calculate_scores(facility_data, priorities).set_index("accommodation_id")
    listing_names = listings.set_index("accommodation_id")["listing_name"].to_dict()

    for accommodation_id in ids:
        rows = (
            selected_evidence[selected_evidence.accommodation_id == accommodation_id]
            .set_index("factor_id")
        )
        r_values, hover_lines = [], []
        for factor_id, factor_name in zip(priorities, factor_names):
            if factor_id in rows.index:
                row = rows.loc[factor_id]
                # If duplicate rows unexpectedly exist, use the last row.
                if isinstance(row, pd.DataFrame):
                    row = row.iloc[-1]
                status = row.get("evidence_status")
                numeric_score = row.get("evidence_score")
                if pd.isna(numeric_score):
                    r_values.append(None)
                    status_text = "Unknown — no recorded evidence"
                else:
                    r_values.append(float(numeric_score))
                    status_text = status_labels.get(status, str(status))
                recorded_date = row.get("recorded_date")
                hover_lines.append(
                    f"{factor_name}: {status_text}"
                    + (f" · {recorded_date}" if pd.notna(recorded_date) else "")
                )
            else:
                r_values.append(None)
                hover_lines.append(f"{factor_name}: Unknown — no recorded evidence")

        # Obtain the personalized weighted score and weighted evidence coverage.
        if accommodation_id in score_table.index:
            score_row = score_table.loc[accommodation_id]
            overall = score_row.get("facility_safety_score")
            coverage = score_row.get("evidence_coverage_pct")
            score_label = f"{overall:.1f}/10" if pd.notna(overall) else "N/A"
            coverage_label = f"{coverage:.0f}%" if pd.notna(coverage) else "0%"
        else:
            score_label, coverage_label = "N/A", "0%"

        fig.add_trace(go.Scatterpolar(
            r=r_values,
            theta=factor_names,
            name=f"{listing_names.get(accommodation_id, f'Accommodation {accommodation_id}')} · {score_label} · {coverage_label} coverage",
            mode="lines+markers",
            fill="toself",
            opacity=0.32,
            marker=dict(size=7, line=dict(width=1, color="white")),
            customdata=[[line] for line in hover_lines],
            hovertemplate="<b>%{theta}</b><br>%{customdata[0]}<extra>%{fullData.name}</extra>",
            connectgaps=False,
        ))

    fig.update_layout(
        template="plotly_white",
        height=650,
        # Keep a dedicated band below the polar plot for the legend.
        margin=dict(l=145, r=145, t=55, b=70),
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=0.015,
            xanchor="center",
            x=0.5,
            font=dict(size=10),
        ),
        polar=dict(
            # Shrink and raise the radar area so the bottom axis label
            # (Guest ID Check) stays above the legend instead of behind it.
            domain=dict(x=[0.08, 0.92], y=[0.27, 0.94]),
            radialaxis=dict(
                visible=True,
                range=[0, 10],
                tickmode="array",
                tickvals=[0, 2, 4, 6, 8, 10],
                ticksuffix="/10",
                gridcolor="#e8e3ee",
            ),
            angularaxis=dict(
                gridcolor="#e8e3ee",
                tickfont=dict(size=10),
            ),
            bgcolor="white",
        ),
        font=dict(color="#302b36"),
        hoverlabel=dict(align="left"),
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

price_min = 60
price_max = max(
    280,
    math.ceil(seasonal_meta['max_price'] / 10) * 10,
)

initial_scored = calculate_scores(facility_data, seasonal_meta['default_top5_ids'])
area_safety_max = max(
    8.5,
    math.floor(float(initial_scored['neighborhood_safety_score'].max()) * 2) / 2,
)
distance_min = 450
distance_max = max(
    1200,
    math.ceil(float(initial_scored['distance_to_station_m'].max()) / 100) * 100,
)

area_safety_by_district = (
    initial_scored.groupby('neighborhood_name')['neighborhood_safety_score']
    .first()
    .to_dict()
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
all_district_options = sorted(seasonal_meta['boroughs'])
district_dropdown_options = [
    {'label': 'All districts (11 boroughs)', 'value': '__all__'}
] + [
    {
        'label': f"{name} (Area {area_safety_by_district[name]:.1f})",
        'value': name,
    }
    for name in all_district_options
]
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

TOP_SORT_COLS = [
    'facility_safety_score',
    'evidence_coverage_pct',
    'neighborhood_safety_score',
    'nightly_price',
    'accommodation_id',
]
TOP_SORT_ASC = [False, False, False, True, True]

initial_personalized = get_personalized_data(DEFAULT_PRIORITY_FACTORS)
initial_mask = matching_mask(
    initial_personalized,
    neighborhoods=None,
    max_budget=DEFAULTS[0],
    min_facility_safety=DEFAULTS[2],
    min_neighborhood_safety=DEFAULT_AREA_SAFETY,
    max_distance=None,
)
initial_matches = (
    initial_personalized.loc[initial_mask]
    .sort_values(TOP_SORT_COLS, ascending=TOP_SORT_ASC, kind='stable')
    .copy()
)
initial_shortlist = initial_matches.head(3)['accommodation_id'].astype(int).tolist()

app = Dash(__name__)
server = app.server

app.title = 'London Solo Female Travel Safety Dashboard'


def step_header(step_num, title, subtitle=None):
    children = [
        html.Span(
            f'STEP {step_num}',
            style={
                'backgroundColor': PURPLE,
                'color': 'white',
                'fontSize': '0.72rem',
                'fontWeight': '700',
                'letterSpacing': '0.06em',
                'padding': '3px 9px',
                'borderRadius': '999px',
                'whiteSpace': 'nowrap',
            }
        ),
        html.Span(
            title,
            style={
                'fontSize': '0.95rem',
                'fontWeight': '700',
                'color': '#302b36',
            }
        ),
    ]
    if subtitle:
        children.append(
            html.Span(
                f'·  {subtitle}',
                style={'fontSize': '0.86rem', 'color': '#625b69'}
            )
        )
    return html.Div(
        children,
        style={
            'display': 'flex',
            'flexWrap': 'wrap',
            'alignItems': 'center',
            'gap': '8px',
            'padding': '2px 4px 0 4px',
        }
    )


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
        html.Header(
            [
                html.H1(
                    app.title,
                    style={
                        'textAlign': 'center',
                        'color': PURPLE,
                        'margin': '0 0 6px 0',
                    }
                ),
                html.P(
                    'Compare London accommodations by budget, neighborhood safety, '
                    'Tube distance, and your top 5 safety priorities.',
                    style={
                        'textAlign': 'center',
                        'color': '#625b69',
                        'fontSize': '0.96rem',
                        'margin': '0',
                    }
                ),
            ]
        ),

        create_safetyscore_formula_description(),

        # Row 1 (Top): Heatmap + Shared Filters side by side
        html.Div(
            [
                step_header(1, 'Explore Area & Preferences', 'Pick a safer borough and set your budget, Tube distance, and top 5 priorities'),
                html.Div(
                    [
                        heatmap_section(PANEL),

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
                                                    'District',
                                                    style={
                                                        'fontSize': '0.84rem',
                                                        'fontWeight': '600',
                                                        'color': '#3b3344',
                                                        'whiteSpace': 'nowrap',
                                                    }
                                                ),
                                                html.Div(
                                                    dcc.Dropdown(
                                                        options=district_dropdown_options,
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
                                                'gap': '8px',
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
                                                'padding': '7px 12px',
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
                                        'gap': '10px',
                                    }
                                ),
                            ],
                            style={
                                'display': 'flex',
                                'flexWrap': 'wrap',
                                'justifyContent': 'space-between',
                                'alignItems': 'center',
                                'gap': '10px',
                                'marginBottom': '14px',
                            }
                        ),

                        # Top 5 Priority Safety Facilities (5 ranked dropdown slots)
                        html.Div(
                            [
                                html.Label(
                                    'Top 5 priority safety facilities '
                                    '(selecting an existing item swaps ranks)',
                                    style={
                                        'display': 'block',
                                        'fontSize': '0.88rem',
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
                                            'repeat(auto-fit, minmax(min(100%, 180px), 1fr))',
                                        'gap': '10px',
                                    }
                                ),
                            ],
                            style={'padding': '2px 4px 14px 4px'}
                        ),

                        # 4 Numeric Sliders (Budget, Facility Safety, Neighborhood Safety, Tube Distance)
                        html.Div(
                            [
                                control(
                                    f'Maximum budget (£{price_min}–£{price_max}/night)',
                                    dcc.Slider(
                                        price_min,
                                        price_max,
                                        5,
                                        value=DEFAULTS[0],
                                        id='budget',
                                        marks={
                                            price_min: f'£{price_min}',
                                            120: '£120',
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
                                    f'Minimum neighborhood safety score (0–{area_safety_max:g})',
                                    dcc.Slider(
                                        0,
                                        area_safety_max,
                                        0.5,
                                        value=DEFAULT_AREA_SAFETY,
                                        id='area-safety',
                                        marks={
                                            0: 'All',
                                            4: '4.0',
                                            6: '6.0',
                                            7.5: '7.5',
                                            area_safety_max: f'{area_safety_max:g}',
                                        },
                                        tooltip={'placement': 'bottom', 'always_visible': False}
                                    )
                                ),

                                control(
                                    f'Maximum distance to Tube station ({distance_min}m–All)',
                                    dcc.Slider(
                                        distance_min,
                                        distance_max,
                                        50,
                                        value=DEFAULTS[3],
                                        id='distance',
                                        marks={
                                            distance_min: f'{distance_min}m',
                                            700: '700m',
                                            950: '950m',
                                            distance_max: 'All',
                                        },
                                        tooltip={'placement': 'bottom', 'always_visible': False}
                                    )
                                )
                            ],
                            style={
                                'display': 'grid',
                                'gridTemplateColumns':
                                    'repeat(auto-fit, minmax(min(100%, 220px), 1fr))',
                                'gap': '14px',
                                'paddingBottom': '6px',
                            }
                        ),
                    ],
                    style={**PANEL, 'overflow': 'visible'}
                ),
                    ],
                    style={
                        'display': 'grid',
                        'gridTemplateColumns':
                            'repeat(auto-fit, minmax(min(100%, 520px), 1fr))',
                        'gap': '20px',
                        'alignItems': 'stretch',
                    }
                ),
            ],
            style={'display': 'grid', 'gap': '10px'}
        ),

        # Row 2 (Below): Matching accommodation table
        html.Div(
            [
                step_header(2, 'Review Matching Stays', 'Browse and sort accommodations that meet all your filters'),
                html.Section(
            [
                html.H2('Matching Accommodation Listing', style={'margin': '0 0 4px 0'}),

                html.Div(
                    [
                        html.Span(
                            id='listing-match-count',
                            style={'color': PURPLE, 'fontWeight': '600'}
                        ),
                        html.Span(
                            'Click any column header to sort.',
                            style={'fontSize': '0.84rem', 'color': '#6b7280'}
                        ),
                    ],
                    style={
                        'display': 'flex',
                        'flexWrap': 'wrap',
                        'justifyContent': 'space-between',
                        'alignItems': 'center',
                        'gap': '8px',
                        'marginBottom': '10px',
                        'fontSize': '0.9rem',
                        'color': '#625b69',
                    }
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
            ],
            style={'display': 'grid', 'gap': '10px'}
        ),

        # Row 3 (Next): Peak Seasonal Trend
        html.Div(
            [
                step_header(3, 'Time Your Booking', 'Check monthly occupancy and booking demand for your travel month'),
                html.Div(
                    build_seasonal_section(db_path=SEASONAL_DB),
                    style={'minWidth': 0}
                ),
            ],
            style={'display': 'grid', 'gap': '10px', 'minWidth': 0}
        ),

        # Row 4 (Bottom): Advanced Comparison Tools — Radar Chart + Price vs. Safety Score
        html.Div(
            [
                step_header(4, 'Advanced Comparison Tools', 'Compare your shortlist by personal safety priorities and budget value'),

                html.Div(
                    [
                        html.Section(
                            [
                                html.H2('Safety Facility Evidence by Accommodation', style={'margin': '0 0 4px 0'}),
                                html.P(
                                    [
                                        html.Strong('Which stay best fits my top 5 priorities? '),
                                        'Compare up to three matching stays side by side.',
                                    ],
                                    style={'margin': '0 0 10px 0', 'color': '#625b69', 'fontSize': '0.9rem'}
                                ),
                                dcc.Dropdown(
                                    id='shortlist-accommodations',
                                    options=[
                                        {
                                            'label': (
                                                f"{row.listing_name} — {row.district} "
                                                f"(£{row.nightly_price:.0f}/night)"
                                            ),
                                            'value': int(row.accommodation_id)
                                        }
                                        for row in initial_matches.itertuples()
                                    ],
                                    value=initial_shortlist,
                                    multi=True,
                                    placeholder='Choose up to three matching accommodations',
                                    clearable=True
                                ),
                                html.Div(
                                    'Scale: Confirmed = 10 · Claimed = 8 · Reported absent = 0 · '
                                    'Unknown = no recorded evidence (shown as a gap, not zero). '
                                    'Coverage shows how many of your 5 priorities have evidence.',
                                    style={
                                        'fontSize': '0.82rem',
                                        'color': '#625b69',
                                        'backgroundColor': '#f7f4fa',
                                        'borderRadius': '8px',
                                        'padding': '7px 11px',
                                        'marginTop': '10px',
                                        'marginBottom': '4px',
                                    }
                                ),
                                dcc.Graph(
                                    id='safety-facility-radar',
                                    figure=make_shortlist_safety_figure(
                                        initial_shortlist, DEFAULT_PRIORITY_FACTORS
                                    ),
                                    responsive=True,
                                    style={'width': '100%', 'minWidth': 0, 'height': '500px'},
                                    config={'displaylogo': False, 'responsive': True}
                                )
                            ],
                            style={**PANEL, 'overflow': 'visible'}
                        ),

                        html.Div(scatter_layout(), style=PANEL),
                    ],
                    style={
                        'display': 'grid',
                        'gridTemplateColumns':
                            'repeat(auto-fit, minmax(min(100%, 520px), 1fr))',
                        'gap': '20px',
                        'alignItems': 'stretch',
                    }
                ),
            ],
            style={'display': 'grid', 'gap': '10px'}
        ),

        create_dashboard_footer(),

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
        TOP_SORT_COLS,
        ascending=TOP_SORT_ASC,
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

    if matched.empty:
        if district != '__all__' and district in area_safety_by_district:
            b_score = area_safety_by_district[district]
            if b_score < area_safety:
                message = (
                    f"{district}'s neighborhood safety score is {b_score:.1f}/10, "
                    f"below your current minimum (≥ {area_safety:.1f}). "
                    f"Lower 'Minimum neighborhood safety score' to ≤ {math.floor(b_score * 2) / 2:.1f} "
                    "or switch District to 'All districts'."
                )
            else:
                message = (
                    f'No matching accommodations in {district} with your current '
                    'budget, facility safety, and Tube distance thresholds. '
                    'Try relaxing one slider.'
                )
        else:
            message = 'No matching accommodations. Try relaxing one of your filters.'
    else:
        message = ''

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



# Keep shortlist choices aligned with every shared filter and priority selection.
@app.callback(
    Output('shortlist-accommodations', 'options'),
    Output('shortlist-accommodations', 'value'),
    Input('budget', 'value'),
    Input('district', 'value'),
    Input('safety', 'value'),
    Input('distance', 'value'),
    Input('area-safety', 'value'),
    Input('priority-factors', 'data'),
    State('shortlist-accommodations', 'value')
)
def update_shortlist_choices(
    budget, district, safety, distance, area_safety, priorities, current_ids
):
    priorities = priorities or DEFAULT_PRIORITY_FACTORS
    scored = get_personalized_data(priorities)

    neighborhoods = None
    if district != '__all__':
        neighborhoods = scored.loc[
            scored['neighborhood_name'].eq(district), 'neighborhood_id'
        ].dropna().unique().tolist()

    max_distance = None if distance == distance_max else distance
    mask = matching_mask(
        scored,
        neighborhoods,
        budget,
        safety,
        area_safety,
        max_distance
    )
    matching = scored.loc[mask].sort_values(
        TOP_SORT_COLS,
        ascending=TOP_SORT_ASC,
        kind='stable'
    )

    options = [
        {
            'label': (
                f"{row.listing_name} — {row.neighborhood_name} "
                f"(£{row.nightly_price:.0f}/night)"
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

    # Keep valid user selections, but always fill the default selection
    # up to three matching accommodations when fewer than three remain.
    if len(retained) < 3:
        for accommodation_id in matching.head(3)['accommodation_id'].astype(int).tolist():
            if accommodation_id not in retained:
                retained.append(accommodation_id)
            if len(retained) == 3:
                break

    return options, retained


@app.callback(
    Output('safety-facility-radar', 'figure'),
    Input('shortlist-accommodations', 'value'),
    Input('priority-factors', 'data')
)
def update_shortlist_comparison(selected_ids, priorities):
    return make_shortlist_safety_figure(
        selected_ids or [],
        priorities or DEFAULT_PRIORITY_FACTORS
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
