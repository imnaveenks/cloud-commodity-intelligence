"""Export a verified cloud JSON snapshot into private standalone HTML."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def standalone(payload):
    page=(ROOT/'dashboard/dist/index.html').read_text()
    css=(ROOT/'dashboard/dist/styles.css').read_text()
    js=(ROOT/'dashboard/dist/app.js').read_text()
    marker="fetch('data/dashboard.json'"
    if marker not in js:raise RuntimeError('Dashboard loader changed; review standalone export')
    encoded=json.dumps(payload,ensure_ascii=True,allow_nan=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    js=js[:js.index(marker)]+f'accept({encoded});\n'
    return page.replace('<link rel="stylesheet" href="styles.css">',f'<style>{css}</style>').replace('<script src="app.js"></script>',f'<script>{js}</script>')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--approved',action='store_true')
    args=parser.parse_args();datetime.strptime(args.run_id,'%Y%m%dT%H%M%S%fZ')
    if args.output.exists():raise FileExistsError('Preserving an existing dashboard export')
    if not args.approved:
        print('OFFLINE PLAN: verify the private completion manifest and dashboard hash, then write local HTML. No AWS calls.')
        return
    import boto3
    config=json.loads((ROOT/'config/aws_config.json').read_text())
    session=boto3.Session(profile_name=config.get('profile'),region_name=config['region']);s3=session.client('s3');bucket=config['bucket_name']
    manifest_key=f"{config['prefixes']['reports']}/run_id={args.run_id}/upload_manifest.json"
    with s3.get_object(Bucket=bucket,Key=manifest_key)['Body'] as body:manifest=json.load(body)
    if manifest.get('status')!='COMPLETE' or manifest.get('run_id')!=args.run_id:raise RuntimeError('Snapshot is not complete')
    key=f"{config['prefixes']['gold']}/run_id={args.run_id}/dashboard.json"
    entries=[x for x in manifest['files'] if x['s3_key']==key]
    if len(entries)!=1:raise RuntimeError('Dashboard is not uniquely listed in the manifest')
    with s3.get_object(Bucket=bucket,Key=key)['Body'] as body:content=body.read()
    if hashlib.sha256(content).hexdigest()!=entries[0]['sha256']:raise RuntimeError('Dashboard hash mismatch')
    payload=json.loads(content)
    if payload.get('run_id')!=args.run_id:raise RuntimeError('Dashboard lineage mismatch')
    html=standalone(payload);args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x') as output:output.write(html)
    print('Verified private dashboard export created; no hosting or publication performed.')


if __name__=='__main__':main()
