"""Offline packaging of the preserved Linux ARM64/Python 3.12 dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 250 * 1024 * 1024


def build(output=None, dependencies=None):
    dependencies = Path(dependencies) if dependencies else ROOT / "deployment/lambda"
    if not dependencies.is_dir():
        raise FileNotFoundError("Prepare the locked Linux ARM64 dependencies first")
    output = Path(output) if output else ROOT / "deployment/commodity-lambda-arm64-python312.zip"
    if output.exists():
        raise FileExistsError(f"Preserving existing artifact: {output}")
    files = {}
    for path in dependencies.rglob("*"):
        if path.is_file() and not any(x in {"__pycache__", ".DS_Store"} for x in path.parts) and path.suffix != ".pyc":
            files[path.relative_to(dependencies).as_posix()] = path
    for base in (ROOT / "src", ROOT / "config", ROOT / "sql"):
        for path in base.rglob("*"):
            if path.is_file() and path.suffix in {".py", ".json", ".sql"}:
                files[path.relative_to(ROOT).as_posix()] = path
    files["lambda_function.py"] = ROOT / "lambda_function.py"
    total = sum(p.stat().st_size for p in files.values())
    if total >= LIMIT:
        raise RuntimeError(f"Package exceeds uncompressed limit: {total}")
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100644 << 16)
            archive.writestr(info, path.read_bytes())
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert sum(x.file_size for x in archive.infolist()) == total
        assert "lambda_function.py" in archive.namelist()
        assert not any(n.endswith('.env') or n.startswith(('backups/', 'data/', 'reports/')) for n in archive.namelist())
    report = {"artifact": output.name, "runtime": "python3.12", "architecture": "arm64",
              "uncompressed_bytes": total, "compressed_bytes": output.stat().st_size,
              "remaining_bytes": LIMIT-total, "file_count":len(files),
              "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
              "linux_runtime_test": "NOT RUN: Docker unavailable"}
    (output.with_suffix(".report.json")).write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dependencies", type=Path)
    args = parser.parse_args()
    build(args.output, args.dependencies)
