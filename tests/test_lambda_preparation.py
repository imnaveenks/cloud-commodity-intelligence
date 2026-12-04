"""Offline regression tests. All network and AWS calls are blocked or mocked."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import lambda_function as handler


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.network = patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden'))
        self.network.start()
        self.addCleanup(self.network.stop)

    def test_paths_default_and_override(self):
        paths = ['src/ingestion/ingest_commodities.py', 'src/transformation/transform_commodities.py',
                 'src/validation/validate_commodities.py', 'src/cloud/upload_to_s3.py']
        for override in [None, '/tmp/commodity-test']:
            with patch.dict(os.environ):
                os.environ.pop('PIPELINE_WORK_DIR', None)
                if override: os.environ['PIPELINE_WORK_DIR'] = override
                for i, path in enumerate(paths):
                    module = load(f'paths{i}', path)
                    self.assertEqual(module.WORK_DIR, Path(override).resolve() if override else ROOT)
                    self.assertEqual(module.BASE_DIR, ROOT)

    def test_handler_isolation_cleanup_and_failure(self):
        scratches = []
        def fake_main(**kwargs):
            scratch = Path(os.environ['PIPELINE_WORK_DIR'])
            self.assertTrue(scratch.is_dir())
            scratches.append(scratch)
            return kwargs
        with patch.dict(os.environ, {'FRED_API_KEY':'offline', 'PIPELINE_WORK_DIR':'original'}):
            with patch.object(handler, 'main', side_effect=fake_main):
                self.assertEqual(handler.lambda_handler({}, None), {'local_only':False})
                handler.lambda_handler({'local_only':True}, None)
            with patch.object(handler, 'main', side_effect=SystemExit(1)):
                with self.assertRaisesRegex(RuntimeError, "Pipeline stage failed"): handler.lambda_handler({}, None)
            self.assertEqual(os.environ['PIPELINE_WORK_DIR'], 'original')
        self.assertNotEqual(*scratches)
        self.assertTrue(all(not p.exists() for p in scratches))
        for event in [[], {'local_only':'false'}]:
            with self.assertRaises(ValueError): handler.lambda_handler(event, None)

    def test_offline_pipeline_and_publication_guards(self):
        import src.run_pipeline as pipeline
        source = sorted((Path(os.environ.get('PIPELINE_FIXTURE_ROOT', ROOT))/'data/raw').iterdir())[-1]
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, {'PIPELINE_WORK_DIR':work, 'FRED_API_KEY':'offline'}):
            ingestion = load('offline_ingestion', 'src/ingestion/ingest_commodities.py')
            fixtures = {c['series_id']:json.loads((source/f"{c['series_id']}.json").read_text()) for c in ingestion.load_commodities()}
            class Response:
                def __init__(self, data): self.data = data
                def raise_for_status(self): pass
                def json(self): return self.data
            def get(session, url, **kwargs):
                return Response(fixtures[kwargs['params']['series_id']])
            def stage(name, path, run_id):
                # Ingestion uses real request parsing and file writing with recorded responses.
                if name == 'Bronze Ingestion':
                    import requests
                    with patch.object(requests.Session, 'get', get), patch.object(sys, 'argv', [str(path), '--run-id', run_id]):
                        runpy.run_path(str(path), run_name='__main__')
                else:
                    pipeline.run_stage_original(name, path, run_id)
            pipeline.run_stage_original = pipeline.run_stage
            with patch.object(pipeline, 'run_stage', side_effect=stage), contextlib.redirect_stdout(io.StringIO()):
                result = pipeline.main(local_only=True)
            self.assertEqual(len(result['stages_completed']), 3)
            run_id = result['run_id']
            uploader = load('offline_uploader', 'src/cloud/upload_to_s3.py')
            report = Path(work)/'reports'/run_id/'data_quality_report.csv'
            data = Path(work)/'data/processed'/run_id/'commodity_prices.parquet'
            self.assertEqual(len(__import__('pandas').read_csv(report)), 32)
            commodities = ingestion.load_commodities()
            uploader.verify_validation(report, data, run_id, commodities)
            # Exercise full upload and replay, with all S3 bytes stored in memory.
            from botocore.exceptions import ClientError
            class S3:
                objects = {}
                writes = 0
                def list_objects_v2(self, Bucket, Prefix, MaxKeys):
                    return {'Contents':[{'Key':key} for key in sorted(self.objects) if key.startswith(Prefix)][:MaxKeys]}
                def get_object(self, Bucket, Key):
                    if Key not in self.objects:
                        raise ClientError({'Error':{'Code':'NoSuchKey'}}, 'GetObject')
                    return {'Body':io.BytesIO(self.objects[Key])}
                def put_object(self, **kw):
                    assert kw['IfNoneMatch'] == '*'
                    assert kw['Key'] not in self.objects
                    self.objects[kw['Key']] = kw['Body']; self.writes += 1
            s3 = S3()
            for is_lambda in [True, False]:
                with patch.dict(os.environ):
                    os.environ.pop('AWS_LAMBDA_FUNCTION_NAME', None)
                    os.environ.pop('AWS_PROFILE', None)
                    if is_lambda: os.environ['AWS_LAMBDA_FUNCTION_NAME'] = 'offline-test'
                    with patch.object(uploader.boto3, 'Session') as session, contextlib.redirect_stdout(io.StringIO()):
                        session.return_value.client.return_value = s3
                        uploader.main(run_id)
                        self.assertEqual('profile_name' in session.call_args.kwargs, not is_lambda)
            self.assertEqual(s3.writes, 13) # 10 raw + parquet + report + manifest; replay writes zero.
            data.write_bytes(data.read_bytes()+b'tampered')
            with self.assertRaisesRegex(RuntimeError, 'fingerprint mismatch'):
                uploader.verify_validation(report, data, run_id, commodities)
            existing = Path(work)/'existing'; existing.write_bytes(b'different')
            with self.assertRaisesRegex(RuntimeError, 'Overwrite prevented'):
                uploader.upload_file(s3, 'offline', existing, next(iter(s3.objects)))

    def test_missing_price_blocks_transformation(self):
        source = sorted((Path(os.environ.get('PIPELINE_FIXTURE_ROOT', ROOT))/'data/raw').iterdir())[-1]
        with tempfile.TemporaryDirectory() as work:
            raw = Path(work)/'data/raw'/source.name
            shutil.copytree(source, raw)
            path = next(raw.glob('*.json'))
            payload = json.loads(path.read_text())
            payload['observations'][0]['value'] = '.'
            path.write_text(json.dumps(payload))
            result = subprocess.run(
                [sys.executable, str(ROOT/'src/transformation/transform_commodities.py'),
                 '--run-id', source.name],
                env={**os.environ, 'PIPELINE_WORK_DIR':work}, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('missing prices', result.stderr)
            self.assertFalse((Path(work)/'data/processed').exists())


    def test_failed_stage_stops_pipeline(self):
        import src.run_pipeline as pipeline
        with patch.object(pipeline, 'run_stage', side_effect=subprocess.CalledProcessError(1, 'offline')) as stage:
            with self.assertRaises(SystemExit): pipeline.main(local_only=False)
            self.assertEqual(stage.call_count, 1)


if __name__ == '__main__': unittest.main()
