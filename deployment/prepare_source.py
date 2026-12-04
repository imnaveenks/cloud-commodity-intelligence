"""Prepare an allowlisted source archive. No GitHub connection or publication."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    output=parser.parse_args().output
    if output.exists():raise FileExistsError('Preserving existing source archive')
    files=[]
    for name in ['README.md','.gitignore','.env.example','lambda_function.py','requirements.txt']:
        files.append(ROOT/name)
    for folder in ['src','tests','sql','docs','infrastructure','.github','dashboard/dist','deployment']:
        for path in (ROOT/folder).rglob('*'):
            if not path.is_file():continue
            relative=path.relative_to(ROOT)
            if path.suffix not in {'.py','.sql','.rst','.json','.html','.css','.js','.sh','.yml','.txt','.mmd','.svg'}:continue
            if any(part in {'__pycache__','lambda','wheels','data'} for part in relative.parts):continue
            if folder=='deployment' and path.name not in {'requirements-lambda.txt','build_package.py','deploy.py','athena_query.py','prepare_source.py','test_linux_package.sh','prepare_dependencies.py','wheel-lock.json','export_dashboard.py'}:continue
            # Preserve historical prototypes locally; export only maintained production modules.
            if path.name in {'test_fred_api.py','verify_commodities.py','verify_s3_data.py','DEPLOYMENT_PLAN.rst','LIVE_DEPLOYMENT_REPORT.rst','OPERATIONS_LOG.rst','PROJECT_COMPLETION_REPORT.rst','resource-inventory.json','FINAL_PRIVATE_REVIEW.rst'}:continue
            files.append(path)
    files.extend([ROOT/'config/commodities.json',ROOT/'config/aws_config.example.json'])
    # Compare against local secrets in memory without printing or copying them.
    from dotenv import dotenv_values
    secrets=[v.encode() for k,v in dotenv_values(ROOT/'.env').items() if v and len(v)>=12]
    for path in files:
        data=path.read_bytes()
        if any(secret in data for secret in secrets):raise RuntimeError('Secret found in source export; archive blocked')
    manifest = {}
    with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(files)):
            data = path.read_bytes()
            if path.suffix in {'.py','.json','.rst'}:
                data = data.replace(b'your-private-commodity-bucket', b'your-private-commodity-bucket')
            name = path.relative_to(ROOT).as_posix()
            manifest[name] = hashlib.sha256(data).hexdigest()
            info = zipfile.ZipInfo(name, date_time=(2020,1,1,0,0,0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100644 << 16)
            archive.writestr(info, data)
        info = zipfile.ZipInfo('SOURCE_MANIFEST.json', date_time=(2020,1,1,0,0,0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (0o100644 << 16)
        archive.writestr(info, json.dumps(manifest,indent=2)+'\n')
    output.with_suffix(output.suffix+'.sha256').write_text(hashlib.sha256(output.read_bytes()).hexdigest()+'  '+output.name+'\n')
    print(f'Prepared source-only archive: {len(set(files))} source files plus hash manifest; no credentials, datasets or backups')


if __name__=='__main__':main()
