
from dash import html


def create_safetyscore_formula_description():

    return html.Div([

        html.P(
            "This dashboard helps solo female travelers compare "
            "accommodations in London based on their budget, "
            "neighborhood safety, and personal safety priorities."
        ),

        html.P([
            html.Strong("Neighborhood Safety Score (0–10): "),
            "A weighted score based on crime safety (65%), "
            "street lighting (15%), and nighttime walkability (20%)."
        ]),

        html.P([
            html.Strong("Facility Safety Score (0–10): "),
            "A personalized weighted score calculated based on "
            "your five ranked safety priorities, with weights of "
            "30%, 25%, 20%, 15%, and 10%, respectively. "
            "Host-confirmed facilities receive 10 points, "
            "host-claimed facilities receive 8 points, "
            "and facilities reported as absent receive 0 points. "
            "Unknown information is excluded from the calculation."
        ]),

        html.P([
            html.Strong("Evidence Coverage: "),
            "The proportion of the selected priority weights "
            "for which facility safety information is available."
        ]),

        html.P([
            html.Strong("Note: "),
            "Higher safety scores indicate better alignment with "
            "the selected safety criteria but do not guarantee "
            "personal safety. The absence of reported safety "
            "incidents does not necessarily indicate the absence "
            "of risk. This dashboard uses synthetic data for "
            "demonstration purposes."
        ], style={
            "fontSize": "13px",
            "color": "#6B7280"
        })

    ], style={
        "fontSize": "14px",
        "lineHeight": "1.6",
        "color": "#333333",
        "marginBottom": "24px"
    })
