from dash import html


def create_safetyscore_formula_description():
    return html.Details(
        [
            html.Summary(
                [
                    html.Span(
                        "ⓘ How Safety Scores Work",
                        style={"fontWeight": "700", "color": "#70449a"},
                    ),
                    html.Span(
                        "  —  Neighborhood (0–10) · Facility (0–10) · Evidence Coverage  (click to expand)",
                        style={"color": "#625b69", "fontWeight": "400"},
                    ),
                ],
                style={
                    "cursor": "pointer",
                    "fontSize": "0.92rem",
                    "listStyle": "none",
                    "userSelect": "none",
                },
            ),
            html.Div(
                [
                    html.Div(
                        [
                            html.Strong("Neighborhood Safety Score (0–10): "),
                            "65% crime safety · 15% street lighting · 20% nighttime walkability.",
                        ]
                    ),
                    html.Div(
                        [
                            html.Strong("Facility Safety Score (0–10): "),
                            "Weighted average of your 5 ranked priorities (30% · 25% · 20% · 15% · 10%). "
                            "Confirmed = 10, Claimed = 8, Absent = 0; Unknown is excluded.",
                        ]
                    ),
                    html.Div(
                        [
                            html.Strong("Evidence Coverage (%): "),
                            "Share of your selected priority weights backed by known facility evidence.",
                        ]
                    ),
                ],
                style={
                    "display": "grid",
                    "gap": "6px",
                    "marginTop": "10px",
                    "paddingTop": "10px",
                    "borderTop": "1px solid #dfd6ea",
                    "fontSize": "0.88rem",
                    "lineHeight": "1.5",
                    "color": "#3b3344",
                },
            ),
        ],
        style={
            "backgroundColor": "#f3eef8",
            "border": "1px solid #e2dce8",
            "borderRadius": "10px",
            "padding": "11px 16px",
            "boxSizing": "border-box",
        },
    )


def create_dashboard_footer():
    return html.Footer(
        "Note: Higher scores reflect alignment with selected criteria and do not guarantee personal safety; "
        "absence of reported incidents does not imply zero risk. Synthetic educational dataset.",
        style={
            "textAlign": "center",
            "fontSize": "0.8rem",
            "color": "#6b7280",
            "padding": "6px 12px 4px 12px",
            "lineHeight": "1.5",
        },
    )
