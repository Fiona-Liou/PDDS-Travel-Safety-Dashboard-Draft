# London Solo Female Travel Safety Dashboard

An interactive Dash application that helps female solo travellers compare accommodation options in London using budget, accommodation-level safety-facility evidence, neighbourhood information, and access to public transport.

> **Important data limitation:** This is an educational prototype. The accommodation listings and associated accommodation/review evidence are synthetic. Transportation distances are illustrative/synthetic and are not verified walking-route distances or travel times. The Safety Score measures documented facility evidence only; it is not a measure of actual crime risk or personal safety. Guest-review-reported concerns are synthetic reports, not verified incidents.

## Project contents

Keep these files together in the same project folder:

```text
PDDS-Travel-Safety-Dashboard-Draft/
├── app.py
├── Team3_safety_score_analysis.py
├── female_solo_travel_safety_v2.db
├── london_boroughs.geojson
├── requirements.txt
└── README.md
```

- `app.py` — main Dash application, shared filters, matching accommodation listing, price-versus-safety scatter plot, transportation-accessibility chart, and shortlisted-accommodation comparison.
- `Team3_safety_score_analysis.py` — geographical safety heatmap and related callbacks.
- `female_solo_travel_safety_v2.db` — SQLite database used by the dashboard.
- `london_boroughs.geojson` — borough boundary data used for the map.
- `requirements.txt` — Python package dependencies.

## Requirements

The project was tested locally with Python 3.9.6 and the following package versions:

- Dash 4.5.0
- pandas 2.3.3
- Plotly 7.1.0
- Gunicorn 23.0.0

Python and SQLite's Python interface are used by the application; `sqlite3`, `pathlib`, and `math` are part of Python's standard library.

## Run locally

1. Download or clone the project repository.
2. Make sure the four project files listed above (`app.py`, `Team3_safety_score_analysis.py`, the `.db` file, and the `.geojson` file) are in the same folder. Keep `requirements.txt` and this README in that folder as well.
3. Open a terminal in the project folder.
4. (Recommended) Create and activate a virtual environment:

   **macOS/Linux**

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

   **Windows PowerShell**

   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

5. Install dependencies:

   **macOS/Linux**

   ```bash
   python3 -m pip install -r requirements.txt
   ```

   **Windows**

   ```powershell
   py -m pip install -r requirements.txt
   ```

6. Start the dashboard:

   **macOS/Linux**

   ```bash
   python3 app.py
   ```

   **Windows**

   ```powershell
   py app.py
   ```

7. Open the local address printed in the terminal. The default Dash address is usually:

   ```text
   http://127.0.0.1:8050/
   ```

8. To stop the server, return to the terminal and press `Ctrl + C`.

## Dashboard use

Use the shared controls to set:

- maximum nightly budget (GBP),
- district,
- minimum Safety Score (0–10), and
- maximum distance to the nearest Tube station (metres).

The matching listing, scatter plot, transportation chart, geographical heatmap, and shortlisted-accommodation comparison are intended to respond to the shared filter state. The shortlist comparison allows the user to select up to three matching accommodations and compare the latest recorded facility evidence and review-reported concerns.

## Safety Score and interpretation

The dashboard displays the Safety Score calculation and data limitations in the application. In summary, the score weights host-confirmed facility evidence as 1.0 and host-claimed evidence as 0.8; reported-absent facilities contribute 0. Unknown facilities are excluded from the score denominator, while Data Coverage indicates how much facility information has a known status. A score of `N/A` should be used when there is no known facility evidence. The score is a comparison of documented facilities, not an objective safety or crime-risk rating.

Review-reported concerns are displayed separately. A concern mentioned in a synthetic review is not evidence that a verified incident occurred and is not automatically treated as a missing facility.

## Data and map attribution

The SQLite database contains the accommodation, neighbourhood, Tube-station, review, safety-factor dictionary, and accommodation-factor evidence tables, together with the `AccommodationSafetyScore` view. The dashboard's map attribution identifies the Greater London Authority (Open Government Licence) and OS data for borough boundaries, and OpenStreetMap contributors and CARTO for the basemap. Retain the attribution shown in the application when redistributing the project.

## Known limitations

- Accommodation, price, and review/evidence records are synthetic and intended for educational analysis.
- Accommodation-to-station distances are illustrative/synthetic; they are not verified walking routes or travel times.
- Guest-review-reported concerns are synthetic and are not independently verified incidents.
- Missing or `UNKNOWN` facility information must not be interpreted as proof that a facility is absent.
- Neighbourhood-level indicators and facility evidence do not establish an individual's actual risk.

## Deployment

The application exposes the Dash WSGI server as `server` in `app.py`. For a compatible hosting environment that uses Gunicorn, the start command is:

```bash
gunicorn app:server
```

The deployment platform must install the dependencies from `requirements.txt` and have the database and GeoJSON files available in the application directory.

## AI-use disclosure

AI tools were used as coding and documentation assistants during development. Team members reviewed, ran, and tested the generated or modified code and remain responsible for the correctness of the database logic, calculations, interpretations, and final application. Update this section to identify the actual tools and meaningful uses by the team before submission, consistent with the course's AI-use disclosure requirement.
