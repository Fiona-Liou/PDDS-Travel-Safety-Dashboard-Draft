from pathlib import Path
import sqlite3
import pandas as pd
import plotly.express as px
import math
from dash import Dash, dcc, html, dash_table, Input, Output

from Team3_safety_score_analysis import heatmap_section, register_heatmap

# Keep the database and this Python file in the same folder.
DB = Path(__file__).resolve().with_name('female_solo_travel_safety_v2.db')

def load_data():
    with sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True) as conn:
        df = pd.read_sql_query("""
            SELECT s.*, s.neighborhood AS district, a.room_type,
                   s.host_confirmed_count + s.host_claimed_count AS facility_count,
                   (SELECT COUNT(*) FROM AccommodationFactor as af
                    JOIN AccommodationSafetyFactor as f USING(factor_id)
                    WHERE af.accommodation_id = s.accommodation_id
                    AND f.factor_type = 'CONCERN') AS concern_count,
                   (SELECT COUNT(*) FROM Review as r
                    WHERE r.accommodation_id = s.accommodation_id) AS review_count
            FROM AccommodationSafetyScore s
            JOIN Accommodation a USING(accommodation_id)
        """, conn)
    return df

def make_figure(df, max_budget, min_score, district, distance):
    df = df.copy()
    df['match'] = 'Outside filters'
    df.loc[filter_data(df, max_budget, district, min_score, distance).index, 'match'] = 'Meets all filters'
    fig = px.scatter(df, x='nightly_price', y='safety_score', color='match',
        hover_name='listing_name',
        hover_data={'district': True, 'room_type': True, 'nightly_price': ':.2f',
                    'safety_score': ':.1f', 'data_coverage': ':.1f', 'nearest_tube_station': True,
                    'distance_to_tube_m': True, 'facility_count': True,
                    'concern_count': True, 'review_count': True, 'match': False},
        labels={'nightly_price':'Nightly price (£)', 'safety_score':'Safety score (0–10)',
                'data_coverage':'Data coverage (%)', 'district':'District', 'room_type':'Room type', 'nearest_tube_station':'Nearest tube station',
                'distance_to_tube_m':'Station distance (m)', 'facility_count':'Documented facilities',
                'concern_count':'Recorded concern entries', 'review_count':'Reviews', 'match':'Threshold status'},
        color_discrete_map={'Meets all filters':'#70449a','Outside filters':'#a4a4ae'},
        category_orders={'match':['Meets all filters','Outside filters']},
        title=None)
    fig.update_traces(marker=dict(size=11, line=dict(width=1,color='white')))
    fig.add_shape(type='rect', x0=0, x1=max_budget, y0=min_score, y1=10,
                  fillcolor='#70449a', opacity=.09, line_width=0, layer='below')
    fig.add_vline(x=max_budget, line_dash='dash', line_color='#70449a')
    fig.add_hline(y=min_score, line_dash='dash', line_color='#70449a')
    fig.update_layout(template='plotly_white', autosize=True, margin=dict(l=65,r=20,t=75,b=65),
        legend=dict(orientation='h', y=1.02, x=0, title_text=''), xaxis_range=[0,max(230, float(df['nightly_price'].max())+10, max_budget+10)], yaxis_range=[0,10.5], yaxis=dict(dtick=1))
    return fig

def filter_data(df, budget, district, safety, distance):
    mask = (df.nightly_price <= budget) & (df.safety_score >= safety) & (df.distance_to_tube_m <= distance)
    if district != '__all__':
        mask &= df.district.eq(district)
    return df.loc[mask].sort_values('safety_score', ascending=False, kind='stable')


# One shared data source and one set of controls for every view.
df = load_data()
DEFAULTS = (100, '__all__', 5, 500)
price_max = max(100, math.ceil(df.nightly_price.max()/10)*10)
distance_max = max(500, math.ceil(df.distance_to_tube_m.max()/100)*100)
PURPLE = '#70449a'
PANEL = {'backgroundColor':'white','border':'1px solid #e2dce8','borderRadius':'10px','padding':'20px','minWidth':0,'boxSizing':'border-box','height':'auto','overflow':'hidden'}
app = Dash(__name__)
server = app.server
app.title = 'London Solo Female Travel Safety Dashboard'

def control(label, component):
    return html.Div([html.Label(label, style={'fontWeight':'600'}), component], style={'minWidth':0,'padding':'8px'})

def placeholder(title, component_id):
    return html.Section([html.H2(title), html.Div(id=component_id, style={'minHeight':'440px'})], style=PANEL)

app.layout = html.Main([
    html.H1(app.title, style={'textAlign':'center','color':PURPLE}),
    html.P('Explore and compare accommodations in London based on your budget, safety preferences, location and access to public transport.'),
    html.Div([
        html.Strong('Understanding the Safety Score (0–10)'),
        html.P('Safety Score = 10 × (confirmed facilities + 0.8 × claimed facilities) / (confirmed + claimed + reported absent facilities). The latest recorded status of each facility is used. Unknown facilities are excluded; data coverage shows the percentage of facilities with known status. Host reports are not independently verified.'),
        html.P('The absence of reported safety concerns does not guarantee safety. The score measures documented security facilities, not actual risk or crime. All accommodation data are synthetic and intended for educational purposes.')
    ], style={**PANEL,'backgroundColor':'#f3eef8'}),
    html.Section([
        html.H2('Shared Filters'),
        html.Div([
            control('Maximum budget (£/night)', dcc.Slider(0,price_max,5,value=DEFAULTS[0],id='budget',tooltip={'always_visible':True})),
            control('District', dcc.Dropdown(options=[{'label':'All districts','value':'__all__'}]+[{'label':x,'value':x} for x in sorted(df.district.dropna().unique())],value=DEFAULTS[1],clearable=False,id='district')),
            control('Minimum safety score (0–10)', dcc.Slider(0,10,0.5,value=DEFAULTS[2],id='safety',tooltip={'always_visible':True})),
            control('Maximum distance to Tube station (m)', dcc.Slider(0,distance_max,50,value=DEFAULTS[3],id='distance',tooltip={'always_visible':True}))
        ],style={'display':'grid','gridTemplateColumns':'repeat(auto-fit, minmax(min(100%, 300px), 1fr))','gap':'16px'}),
        html.Button('Reset filters',id='reset',n_clicks=0)
    ],style=PANEL),
    html.Section([
        html.H2('Matching Accommodation Listing'),
        html.P(id='listing-match-count',style={'color':PURPLE,'fontWeight':'bold'}),
        html.P('Click column headers to sort ascending or descending.'),
        dash_table.DataTable(id='matching-listing',columns=[
            {'name':label,'id':key,'type':typ} for label,key,typ in [
                ('Accommodation','listing_name','text'),('District','district','text'),('Price/night (£)','nightly_price','numeric'),('Safety Score (0–10)','safety_score','numeric'),('Nearest Tube Station','nearest_tube_station','text'),('Distance (m)','distance_to_tube_m','numeric')]],
            sort_action='native',sort_mode='single',sort_by=[{'column_id':'safety_score','direction':'desc'}],page_action='native',page_size=10,page_current=0,
            style_table={'overflowX':'auto'},style_header={'backgroundColor':PURPLE,'color':'white','fontWeight':'bold'},style_cell={'padding':'10px','textAlign':'left','whiteSpace':'normal','height':'auto','minWidth':'90px'},style_data_conditional=[{'if':{'row_index':'odd'},'backgroundColor':'#f7f4fa'}]),
        html.P(id='empty-message')
    ],style=PANEL),
    html.Div([
        html.Section([html.H2('Price vs. Safety Score'),html.P(id='scatter-match-count'),html.Small('Purple points meet all four filters. Grey points remain visible for comparison. The shaded area shows only the price and safety thresholds.'),dcc.Graph(id='scatter', responsive=True, style={'width':'100%','height':'440px','minWidth':0}, config={'displaylogo':False,'responsive':True})],style=PANEL),
        placeholder('Tube Station Accessibility','tube-placeholder'),
        heatmap_section(PANEL),
        placeholder('Visualization 4','plot4-placeholder')
    ],style={'display':'grid','gridTemplateColumns':'repeat(auto-fit, minmax(min(100%, 480px), 1fr))','gap':'20px','alignItems':'stretch','gridAutoRows':'auto'}),
    # The heatmap uses the same matching accommodation IDs as the listing.
    dcc.Store(id='shared-matches')
],style={'maxWidth':'1400px','margin':'auto','padding':'24px','fontFamily':'Arial, sans-serif','backgroundColor':'#faf8fc','display':'grid','gap':'20px','color':'#302b36'})

@app.callback(
    Output('matching-listing','data'), Output('listing-match-count','children'),
    Output('empty-message','children'), Output('matching-listing','page_current'),
    Output('scatter','figure'), Output('scatter-match-count','children'), Output('shared-matches','data'),
    Input('budget','value'), Input('district','value'), Input('safety','value'), Input('distance','value'))
def update_dashboard(budget,district,safety,distance):
    matched = filter_data(df,budget,district,safety,distance)
    columns = ['listing_name','district','nightly_price','safety_score','nearest_tube_station','distance_to_tube_m']
    records = matched[columns].astype(object).where(pd.notna(matched[columns]),None).to_dict('records')
    count = f'{len(matched)} / {len(df)} accommodations meet all filters'
    message = 'No matching accommodations. Try relaxing your filters.' if matched.empty else ''
    fig = make_figure(df,budget,safety,district,distance)
    return records,count,message,0,fig,count,{'accommodation_ids':matched.accommodation_id.tolist(),'budget':budget,'district':district,'safety':safety,'distance':distance}

@app.callback(Output('budget','value'),Output('district','value'),Output('safety','value'),Output('distance','value'),Input('reset','n_clicks'),prevent_initial_call=True)
def reset_filters(n):
    return DEFAULTS

register_heatmap(
    app,
    Input('shared-matches', 'data'),
    lambda matches, _rows: set(matches['accommodation_ids']) if matches else set(),
)

if __name__ == '__main__':
    app.run(debug=False)
