"""One point represent an accommodation, main filters highlight rather than remove points."""
import plotly.graph_objects as go
from facility_safety_score import matching_mask

PURPLE = '#65438e'
GREY = '#a1a1aa'

def create_scatterplot(df, max_budget, neighborhoods, min_facility_safety, min_neighborhood_safety, max_distance=None):
    mask = matching_mask(df, neighborhoods, max_budget, min_facility_safety, min_neighborhood_safety, max_distance)
    valid = df.facility_safety_score.notna() & df.nightly_price.notna()
    fig = go.Figure()
    fig.add_shape(type="rect", x0=0,x1=max_budget,y0=min_facility_safety,y1=10,fillcolor=PURPLE,opacity=.09,line_width=0,layer='below')
    fig.add_vline(x=max_budget,line_color=PURPLE,line_dash='dash',line_width=2)
    fig.add_hline(y=min_facility_safety,line_color=PURPLE,line_dash="dash",line_width=2)
    for selection, name, color in [(~mask,'Outside filters',GREY),(mask,'Meets all filters',PURPLE)]:
        part = df[selection & valid]
        fig.add_trace(go.Scatter(x=part.nightly_price,y=part.facility_safety_score,mode='markers',name=name,
            marker=dict(color=color,size=11,line=dict(color='white',width=1)),
            customdata=part[['listing_name','neighborhood_name','neighborhood_safety_score','evidence_coverage_pct','station_name','distance_to_station_m']],
            hovertemplate='<b>%{customdata[0]}</b><br>Neighborhood: %{customdata[1]}<br>Nightly price: £%{x:.2f}<br>Facility safety: %{y:.2f}/10<br>Neighborhood safety: %{customdata[2]:.2f}/10<br>Evidence coverage: %{customdata[3]:.1f}%<br>Assigned Tube station: %{customdata[4]}<br>Straight-line distance: %{customdata[5]:.0f} m<extra></extra>'))
    fig.update_layout(template='plotly_white',height=480,margin=dict(l=65, r=20, t=20, b=55),
        legend=dict(orientation='h',y=1.02,x=0),hovermode='closest',font=dict(family='Arial',size=13),
        xaxis=dict(title='Nightly price (£)',range=[0,max(float(df.nightly_price.max()),max_budget)*1.04],gridcolor='#ececf0'),
        yaxis=dict(title='Facility safety score (0–10)',range=[0,10.2],dtick=1,gridcolor='#ececf0'))
    count = f'{int(mask.sum())} / {len(df)} accommodations meet all filters'
    missing = int((~valid).sum())
    if missing: count += f' · {missing} cannot be plotted (missing score or price)'
    fig.update_traces(showlegend=False)
    fig.update_layout(
        showlegend=False,
        margin=dict(l=65, r=20, t=20, b=55),
        height=480
    )

    fig.update_yaxes(
        range=[-0.2, 10.3],
        tick0=0,
        dtick=1
    )

    return fig, count

def scatter_layout():
    from dash import html, dcc
    dot = lambda color: {
        'display': 'inline-block', 'width': '10px', 'height': '10px',
        'borderRadius': '50%', 'backgroundColor': color, 'marginRight': '6px',
        'verticalAlign': 'middle'
    }
    swatch = {
        'display': 'inline-block', 'width': '12px', 'height': '10px',
        'backgroundColor': 'rgba(101, 67, 142, 0.14)',
        'border': f'1px dashed {PURPLE}', 'marginRight': '6px',
        'verticalAlign': 'middle'
    }
    return html.Div([
        html.H2('Price vs. Facility Safety Score', style={'margin': '0 0 4px 0'}),
        html.P([
            html.Strong('Am I getting good safety for my budget? '),
            'Find high-safety stays inside your shaded target zone.',
        ], style={'margin': '0 0 8px 0', 'color': '#625b69', 'fontSize': '0.9rem'}),
        html.Div([
            html.Span(id='scatter-count', style={'color': '#70449a', 'fontWeight': '600'}),
            html.Span([html.Span(style=dot(PURPLE)), 'Meets all filters']),
            html.Span([html.Span(style=dot(GREY)), 'Outside filters']),
            html.Span([html.Span(style=swatch), 'Target zone']),
        ], style={
            'display': 'flex', 'flexWrap': 'wrap', 'alignItems': 'center',
            'gap': '12px', 'fontSize': '0.84rem', 'color': '#4b5563',
            'marginBottom': '8px'
        }),
        dcc.Graph(id='price-safety-scatter', config={'displaylogo': False}),
    ])
