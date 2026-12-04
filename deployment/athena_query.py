"""Explicitly approved Athena validation. SELECT only; queries may incur charges."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import time

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--query',choices=['athena_acceptance.sql','athena_market_summary.sql'],default='athena_acceptance.sql')
    parser.add_argument('--approved',action='store_true')
    args=parser.parse_args();datetime.strptime(args.run_id,'%Y%m%dT%H%M%S%fZ')
    sql=(ROOT/'sql'/args.query).read_text().replace('${RUN_ID}',args.run_id)
    if not args.approved:print('OFFLINE PREVIEW ONLY:\n'+sql);return
    import boto3
    config=json.loads((ROOT/'config/aws_config.json').read_text())
    session=boto3.Session(profile_name=config.get('profile'),region_name=config['region'])
    s3=session.client('s3');key=f"reports/run_id={args.run_id}/upload_manifest.json"
    with s3.get_object(Bucket=config['bucket_name'],Key=key)['Body'] as body:manifest=json.load(body)
    if manifest.get('status')!='COMPLETE' or manifest.get('run_id')!=args.run_id:raise RuntimeError('Snapshot is not published')
    athena=session.client('athena')
    query_id=athena.start_query_execution(QueryString=sql,WorkGroup='commodity-executive',
        QueryExecutionContext={'Database':'commodity_intelligence'})['QueryExecutionId']
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        execution=athena.get_query_execution(QueryExecutionId=query_id)['QueryExecution']
        state=execution['Status']['State']
        if state=='SUCCEEDED':
            # These two queries have at most ten data rows.
            rows=athena.get_query_results(QueryExecutionId=query_id)['ResultSet']['Rows']
            print(json.dumps({'query_id':query_id,'bytes_scanned':execution['Statistics'].get('DataScannedInBytes',0),'rows':rows},indent=2))
            return
        if state in ('FAILED','CANCELLED'):raise RuntimeError('Athena query did not succeed; inspect its execution record')
        time.sleep(2)
    athena.stop_query_execution(QueryExecutionId=query_id)
    raise TimeoutError('Query stopped after 120 seconds; scanned bytes may be billed')


if __name__=='__main__':main()
