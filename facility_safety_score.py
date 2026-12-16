from pathlib import Path
import sqlite3
from contextlib import closing
import pandas as pd

DB = Path(__file__).with_name('london_safety_3nf_final.db')

def load_data():
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True)) as conn:
        listings = pd.read_sql_query(
            '''SELECT a.accommodation_id, a.listing_name,
            a.nightly_price, a.neighborhood_id, n.name AS neighborhood_name,
            s.neighborhood_safety_score FROM Accommodation as a
            JOIN Neighborhood as n ON a.neighborhood_id = n.neighborhood_id
            LEFT JOIN v_neighborhood_map_summary as s ON a.neighborhood_id=s.neighborhood_id
            ''', conn)
        evidence = pd.read_sql_query('SELECT * FROM v_latest_facility_evidence', conn)
        factors = pd.read_sql_query("SELECT * FROM AccommodationSafetyFactor WHERE factor_type='FACILITY'", conn)
        weights = pd.read_sql_query('SELECT * FROM SafetyPriorityWeight ORDER BY priority_rank', conn)
    return listings, evidence, factors, weights

def default_priorities(factors):
    return factors.dropna(subset=['default_priority_rank']).sort_values('default_priority_rank').factor_id.tolist()

def calculate_scores(data, priorities):
    listings, evidence, factors, weights = data
    if len(priorities)!=5 or len(set(priorities))!=5 or not set(priorities)<=set(factors.factor_id):
        raise ValueError('Select five distinct facility safety factors.')
    ranked = pd.DataFrame({'factor_id': priorities, 'priority_rank': range(1,6)}).merge(weights, on='priority_rank', validate='one_to_one')
    rows = evidence.merge(ranked[['factor_id','weight_value']], on='factor_id', validate='many_to_one')
    rows['known_weight'] = rows.weight_value.where(rows.evidence_score.notna(), 0)
    rows['weighted_score'] = rows.evidence_score.fillna(0)*rows.weight_value
    totals = rows.groupby('accommodation_id')[['known_weight','weighted_score']].sum()
    totals['facility_safety_score'] = (totals.weighted_score/totals.known_weight.replace(0,float('nan'))).round(2)
    totals['evidence_coverage_pct'] = (100*totals.known_weight).round(1)
    return listings.merge(totals[['facility_safety_score','evidence_coverage_pct']], on='accommodation_id', how='left', validate='one_to_one')

def neighborhood_mask(df, neighborhoods, min_safety):
    # which accommosation are in the selected neighborhoods and meet the min safety score
    selected = df.neighborhood_id.notna() if neighborhoods is None else df.neighborhood_id.isin(neighborhoods)
    return selected & df.neighborhood_safety_score.ge(min_safety)

def matching_mask(df, neighborhoods, max_budget, min_facility_safety, min_neighborhood_safety, max_distance=None):
    """None disables the distance limit; neighborhoods is a list of IDs or None."""
    mask = (neighborhood_mask(df, neighborhoods, min_neighborhood_safety)
            & df.nightly_price.le(max_budget)
            & df.facility_safety_score.ge(min_facility_safety))
    if max_distance is not None:
        mask &= df.distance_to_station_m.le(max_distance)
    return mask.fillna(False)
