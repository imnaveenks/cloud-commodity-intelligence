"""Build reproducible SQL intelligence from a fingerprint-validated Silver snapshot."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import sys

import pandas as pd

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR))
from src.cloud.upload_to_s3 import verify_validation


def calculate_gold(silver):
    if silver.empty or silver['run_id'].nunique() != 1:
        raise ValueError('Gold requires exactly one nonempty snapshot')
    if silver.duplicated(['series_id', 'observation_date']).any():
        raise ValueError('Duplicate monthly observations')
    for _, group in silver.groupby('series_id'):
        dates = pd.DatetimeIndex(group['observation_date']).sort_values()
        if not dates.equals(pd.date_range(dates.min(), dates.max(), freq='MS')):
            raise ValueError('Monthly history must be continuous')
    if silver['price'].isna().any() or not silver['price'].map(math.isfinite).all() or not silver['price'].gt(0).all():
        raise ValueError('Prices must be positive and complete')
    frame = silver.copy()
    frame['observation_date'] = frame['observation_date'].dt.strftime('%Y-%m-%d')
    # Dates are ISO text inside SQLite; all calculations use ordered monthly observations.
    frame = frame.drop(columns=['vintage_start', 'vintage_end', 'ingested_at'], errors='ignore')
    with sqlite3.connect(':memory:') as connection:
        connection.create_function('SQRT', 1, lambda value: math.sqrt(value) if value is not None else None)
        frame.to_sql('silver', connection, index=False)
        gold = pd.read_sql_query((BASE_DIR/'sql/market_intelligence.sql').read_text(), connection)
    gold['observation_date'] = pd.to_datetime(gold['observation_date'])
    if len(gold) != len(silver):
        raise RuntimeError('Gold row count mismatch')
    return gold


def main(run_id):
    from datetime import datetime
    datetime.strptime(run_id, '%Y%m%dT%H%M%S%fZ')
    work = Path(os.environ.get('PIPELINE_WORK_DIR', BASE_DIR)).resolve()
    data = work/'data/processed'/run_id/'commodity_prices.parquet'
    commodities = json.loads((BASE_DIR/'config/commodities.json').read_text())
    verify_validation(work/'reports'/run_id/'data_quality_report.csv', data, run_id, commodities)
    gold = calculate_gold(pd.read_parquet(data))
    target = work/'data/gold'/run_id
    target.mkdir(parents=True, exist_ok=False)
    parquet = target/'market_intelligence.parquet'
    gold.to_parquet(parquet, index=False, compression='snappy', version='1.0', coerce_timestamps='us')
    # Standard JSON has null for undefined early-history indicators, never NaN.
    rows = json.loads(gold.assign(observation_date=gold['observation_date'].dt.strftime('%Y-%m-%d')).to_json(orient='records'))
    payload = {'run_id':run_id,'source':'IMF Primary Commodity Prices via FRED',
               'data_classification':'Private analysis; redistribution permission not established',
               'observation_end':gold.observation_date.max().strftime('%Y-%m-%d'),
               'rows':rows}
    (target/'dashboard.json').write_text(json.dumps(payload, allow_nan=False, separators=(',',':'))+'\n')
    paths = [parquet, target/'dashboard.json']
    manifest = {'run_id':run_id,'silver_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),
                'row_count':len(gold),'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}
    (target/'gold_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(f'Gold validated: {len(gold)} rows, {gold.series_id.nunique()} commodities')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--run-id',required=True)
    main(parser.parse_args().run_id)
