"""Create explicitly synthetic FRED-shaped observations for clean-checkout tests."""
import argparse
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--work-dir',type=Path,required=True)
    target=parser.parse_args().work_dir/'data/raw/20261204T000000000000Z'
    target.mkdir(parents=True,exist_ok=False)
    for i,commodity in enumerate(json.loads((ROOT/'config/commodities.json').read_text())):
        observations=[]
        for month in range(30):
            observations.append({'date':f'{1992+month//12:04}-{month%12+1:02}-01',
                'value':str(100*(i+1)*(1+.01*month)), 'realtime_start':'2026-12-04','realtime_end':'2026-12-04'})
        (target/f"{commodity['series_id']}.json").write_text(json.dumps({'count':30,'observations':observations}))
    print('Synthetic test fixtures generated; no market data or credentials included.')


if __name__=='__main__':main()
