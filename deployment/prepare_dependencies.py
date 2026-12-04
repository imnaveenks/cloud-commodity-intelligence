"""Recreate Lambda dependencies from hash-locked ARM64 wheels, preserving licenses."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import stat
import urllib.request
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def download(entry, cache):
    name,version=entry['filename'].split('-')[:2]
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/{version}/json',timeout=30) as response:
        metadata=json.load(response)
    candidate=next((x for x in metadata['urls'] if x['filename']==entry['filename']),None)
    if not candidate or candidate['digests']['sha256']!=entry['sha256']:
        raise RuntimeError('Registry wheel does not match the reviewed lock')
    target=cache/entry['filename'];temporary=target.with_suffix(target.suffix+'.part')
    if temporary.exists():raise FileExistsError('Preserving an existing partial download')
    with urllib.request.urlopen(candidate['url'],timeout=60) as response,temporary.open('xb') as output:
        shutil.copyfileobj(response,output)
    if hashlib.sha256(temporary.read_bytes()).hexdigest()!=entry['sha256']:
        raise RuntimeError('Wheel checksum mismatch; temporary file retained for inspection')
    temporary.replace(target)


def prepare(wheels, target, allow_download=False):
    if target.exists():raise FileExistsError('Preserving existing dependency directory')
    lock=json.loads((ROOT/'deployment/wheel-lock.json').read_text())
    wheels.mkdir(parents=True,exist_ok=True)
    for entry in lock['wheels']:
        file=wheels/entry['filename']
        if not file.exists():
            if not allow_download:raise FileNotFoundError(f'Missing locked wheel: {entry["filename"]}; use --download to fetch it')
            download(entry,wheels)
        if hashlib.sha256(file.read_bytes()).hexdigest()!=entry['sha256']:
            raise RuntimeError('Cached wheel checksum mismatch; preserving existing files')
    target.mkdir(parents=True)
    omitted=0;files=0
    for entry in lock['wheels']:
        with zipfile.ZipFile(wheels/entry['filename']) as archive:
            for member in archive.infolist():
                path=Path(member.filename)
                if member.is_dir():continue
                if path.is_absolute() or '..' in path.parts or stat.S_ISLNK(member.external_attr>>16):
                    raise RuntimeError('Unsafe wheel path')
                if any(part in {'tests','test','__pycache__'} for part in path.parts) or path.suffix=='.pyc':
                    omitted+=1;continue
                if path.parts[0].endswith('.data'):
                    if path.parts[1] in {'purelib','platlib'}:path=Path(*path.parts[2:])
                    elif path.parts[1]=='scripts':path=Path('bin',*path.parts[2:])
                    else:raise RuntimeError('Unsupported wheel data layout')
                output=target/path;output.parent.mkdir(parents=True,exist_ok=True)
                content=archive.read(member)
                if output.exists() and output.read_bytes()!=content:raise RuntimeError('Conflicting wheel files')
                output.write_bytes(content);output.chmod(0o644);files+=1
    size=sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
    print(json.dumps({'locked_wheels':len(lock['wheels']),'files':files,'omitted_test_cache_files':omitted,'dependency_bytes':size},indent=2))
    return size


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--wheels',type=Path,default=ROOT/'deployment/wheels')
    parser.add_argument('--target',type=Path,required=True);parser.add_argument('--download',action='store_true')
    args=parser.parse_args();prepare(args.wheels,args.target,args.download)
