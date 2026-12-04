import contextlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lambda_function
from src.analytics.build_gold import calculate_gold
from src.cloud.register_catalog import register_snapshot


def synthetic():
    frames=[]
    config=json.loads((ROOT/'config/commodities.json').read_text())
    for i,c in enumerate(config):
        dates=pd.date_range('1992-01-01',periods=30,freq='MS')
        prices=100*np.cumprod(1+np.array([.01,-.02,.03,.04,-.01]*6))*(i+1)
        frames.append(pd.DataFrame({'observation_date':dates,'commodity':c['name'],'series_id':c['series_id'],
            'category':c['category'],'price':prices,'currency':'USD','unit':c['unit'],'source':'FRED',
            'run_id':'20261204T000000000000Z'}))
    return pd.concat(frames,ignore_index=True)


class PlatformTests(unittest.TestCase):
    def setUp(self):
        blocker=patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden in tests'))
        blocker.start();self.addCleanup(blocker.stop)

    def test_sql_indicators_match_independent_pandas_calculations(self):
        frame=synthetic();gold=calculate_gold(frame)
        for series,group in frame.groupby('series_id'):
            result=gold[gold.series_id==series].reset_index(drop=True)
            price=group.price.reset_index(drop=True)
            expected=price.pct_change()*100
            np.testing.assert_allclose(result.mom_pct,expected,equal_nan=True,rtol=1e-10)
            np.testing.assert_allclose(result.yoy_pct,price.pct_change(12)*100,equal_nan=True,rtol=1e-10)
            np.testing.assert_allclose(result.moving_average_12m,price.rolling(12).mean(),equal_nan=True)
            np.testing.assert_allclose(result.volatility_12m_pct,expected.rolling(12).std(ddof=1),equal_nan=True,rtol=1e-9)
            self.assertEqual(result.price_index.iloc[0],100)

    def test_gold_rejects_gaps_duplicates_and_mixed_snapshots(self):
        frame=synthetic()
        for bad in [frame.drop(index=1),pd.concat([frame,frame.iloc[[0]]]),frame.assign(run_id=['wrong']+list(frame.run_id[1:]))]:
            with self.assertRaises(ValueError):calculate_gold(bad)

    def test_secure_parameter_decryption_and_no_environment_leak(self):
        with patch.dict(os.environ,{'FRED_API_KEY_PARAMETER':'/test/key','FRED_API_KEY':'previous'}):
            with patch('boto3.client') as client,patch.object(lambda_function,'main',return_value={'status':'SUCCESS'}):
                client.return_value.get_parameter.return_value={'Parameter':{'Type':'SecureString','Value':'test-secret-value'}}
                with contextlib.redirect_stdout(io.StringIO()) as logs:
                    lambda_function.lambda_handler({},None)
                client.return_value.get_parameter.assert_called_once_with(Name='/test/key',WithDecryption=True)
                self.assertEqual(os.environ['FRED_API_KEY'],'previous')
                self.assertNotIn('test-secret-value',logs.getvalue())
                client.return_value.get_parameter.return_value['Parameter']['Type']='String'
                with self.assertRaisesRegex(RuntimeError,'SecureString'):lambda_function.lambda_handler({},None)

    def test_scheduler_correlation_logging_excludes_other_payload_fields(self):
        event={'trigger':'scheduler','scheduled_time':'2026-12-04T08:00:00Z',
               'execution_id':'safe-test-id','api_key':'do-not-log-this-value'}
        with patch.dict(os.environ,{'FRED_API_KEY':'offline'}),patch.object(lambda_function,'main',return_value={'status':'SUCCESS'}):
            with contextlib.redirect_stdout(io.StringIO()) as logs:
                lambda_function.lambda_handler(event,None)
        self.assertIn('safe-test-id',logs.getvalue())
        self.assertNotIn('do-not-log-this-value',logs.getvalue())

    def test_healthcheck_has_no_cloud_or_ingestion_calls(self):
        with patch('boto3.client',side_effect=AssertionError('Cloud forbidden')),patch.object(lambda_function,'main',side_effect=AssertionError('Pipeline forbidden')):
            result=lambda_function.lambda_handler({'action':'healthcheck'},None)
            self.assertEqual(result['status'],'IMPORTS_OK')

    def test_catalog_requires_complete_manifest_and_handles_replay(self):
        session=MagicMock();glue=session.client.return_value
        descriptor={'Columns':[],'Location':'s3://unused/'}
        glue.get_table.return_value={'Table':{'StorageDescriptor':descriptor}}
        manifest={'status':'COMPLETE','run_id':'20261204T000000000000Z'}
        with patch.dict(os.environ,{'GLUE_DATABASE':'commodity_intelligence'}):
            with self.assertRaises(RuntimeError):register_snapshot(session,'bucket',manifest['run_id'],{'status':'INCOMPLETE'},True)
            session.client.assert_not_called()
            glue.batch_create_partition.return_value={}
            register_snapshot(session,'bucket',manifest['run_id'],manifest,True)
            self.assertEqual(glue.batch_create_partition.call_count,2)
            locations=[x.kwargs['PartitionInputList'][0]['StorageDescriptor']['Location'] for x in glue.batch_create_partition.call_args_list]
            self.assertTrue(locations[1].endswith('/parquet/'))
            glue.batch_create_partition.return_value={'Errors':[{'ErrorDetail':{'ErrorCode':'AlreadyExistsException'}}]}
            glue.get_partition.return_value={'Partition':{'StorageDescriptor':{'Location':'wrong'}}}
            with self.assertRaisesRegex(RuntimeError,'conflicting'):register_snapshot(session,'bucket',manifest['run_id'],manifest,False)

    def test_full_gold_stage_and_corruption_blocks_publication(self):
        source=sorted((Path(os.environ.get('PIPELINE_FIXTURE_ROOT',ROOT))/'data/raw').iterdir())[-1]
        with tempfile.TemporaryDirectory() as work:
            import shutil
            shutil.copytree(source,Path(work)/'data/raw'/source.name)
            env={**os.environ,'PIPELINE_WORK_DIR':work,'ENABLE_GOLD':'true'}
            for stage in ['transformation/transform_commodities.py','validation/validate_commodities.py','analytics/build_gold.py']:
                result=subprocess.run([sys.executable,str(ROOT/'src'/stage),'--run-id',source.name],env=env,capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
            gold_dir=Path(work)/'data/gold'/source.name
            payload=json.loads((gold_dir/'dashboard.json').read_text())
            self.assertEqual(len(payload['rows']),len(pd.read_parquet(gold_dir/'market_intelligence.parquet')))
            from botocore.exceptions import ClientError
            class S3:
                def __init__(self): self.objects={}; self.writes=0
                def list_objects_v2(self, Bucket, Prefix, MaxKeys):
                    return {'Contents':[{'Key':k} for k in sorted(self.objects) if k.startswith(Prefix)][:MaxKeys]}
                def get_object(self, Bucket, Key):
                    if Key not in self.objects:raise ClientError({'Error':{'Code':'NoSuchKey'}},'GetObject')
                    return {'Body':io.BytesIO(self.objects[Key])}
                def put_object(self, **kw):
                    assert kw['IfNoneMatch']=='*' and kw['Key'] not in self.objects
                    self.objects[kw['Key']]=kw['Body']; self.writes+=1
            with patch.dict(os.environ,{**env,'ENABLE_CATALOG':'true','GLUE_DATABASE':'commodity_intelligence'}):
                spec=importlib.util.spec_from_file_location('complete_uploader',ROOT/'src/cloud/upload_to_s3.py')
                module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
                s3=S3()
                def registered(session,bucket,run_id,manifest,gold_enabled):
                    self.assertIn(f'reports/run_id={run_id}/upload_manifest.json',s3.objects)
                    self.assertTrue(gold_enabled)
                with patch.object(module.boto3,'Session') as session,patch('src.cloud.register_catalog.register_snapshot',side_effect=registered) as register,contextlib.redirect_stdout(io.StringIO()):
                    session.return_value.client.return_value=s3
                    module.main(source.name);module.main(source.name)
                    self.assertEqual(register.call_count,2)
                self.assertEqual(s3.writes,16)
                self.assertTrue(any('/parquet/market_intelligence.parquet' in k for k in s3.objects))
            (gold_dir/'dashboard.json').write_text('{}')
            with patch.dict(os.environ,env):
                spec=importlib.util.spec_from_file_location('uploader_gold',ROOT/'src/cloud/upload_to_s3.py')
                module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
                with patch.object(module.boto3,'Session',side_effect=AssertionError('Must not connect')):
                    with self.assertRaisesRegex(RuntimeError,'Gold file fingerprint'):module.main(source.name)

    def test_child_interpreter_imports_project_dependencies(self):
        import src.run_pipeline as pipeline
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            (base/'stages').mkdir()
            (base/'runtime_dependency.py').write_text('VALUE = 42\n')
            script=base/'stages/check.py'
            script.write_text('import runtime_dependency\nassert runtime_dependency.VALUE == 42\n')
            with patch.object(pipeline,'BASE_DIR',base):
                pipeline.run_stage('Dependency path regression',script,'20261204T000000000000Z')

    def test_deployment_preserves_active_schedule_unless_explicitly_changed(self):
        from deployment.deploy import schedule_state
        self.assertEqual(schedule_state(),'DISABLED')
        self.assertEqual(schedule_state('ENABLED'),'ENABLED')
        self.assertEqual(schedule_state('ENABLED','DISABLED'),'DISABLED')
        with self.assertRaises(ValueError): schedule_state('invalid')

    def test_standalone_dashboard_escapes_data_and_has_no_network_loader(self):
        from deployment.export_dashboard import standalone
        html=standalone({'run_id':'test','rows':[], 'note':'</script><img src=x onerror=alert(1)>'})
        self.assertNotIn('</script><img',html)
        self.assertNotIn("fetch('data/dashboard.json'",html)
        self.assertNotIn('src="app.js"',html)
        self.assertIn('\\u003c',html)

    def test_dependency_wheel_lock_covers_exact_pinned_versions(self):
        requirements=dict(line.strip().split('==') for line in (ROOT/'deployment/requirements-lambda.txt').read_text().splitlines() if line.strip())
        lock=json.loads((ROOT/'deployment/wheel-lock.json').read_text())['wheels']
        versions={item['filename'].split('-')[0].replace('_','-').lower():item['filename'].split('-')[1] for item in lock}
        self.assertEqual(versions,requirements)
        for item in lock:
            self.assertRegex(item['sha256'],r'^[0-9a-f]{64}$')
            self.assertGreater(item['bytes'],0)

    def test_infrastructure_security_and_deployment_defaults(self):
        template=json.loads((ROOT/'infrastructure/platform.template.json').read_text())
        resources=template['Resources'];function=resources['Pipeline']['Properties']
        self.assertEqual(function['Runtime'],'python3.12');self.assertEqual(function['Architectures'],['arm64'])
        self.assertNotIn('FRED_API_KEY',function['Environment']['Variables'])
        self.assertEqual(template['Parameters']['ScheduleState']['Default'],'DISABLED')
        self.assertEqual(resources['LogGroup']['Properties']['RetentionInDays'],14)
        schedule=resources['Schedule']['Properties']
        self.assertEqual(schedule['ScheduleExpression'],'cron(0 8 ? * MON,THU *)')
        self.assertEqual(schedule['ScheduleExpressionTimezone'],'Australia/Perth')
        heartbeat=resources['MissingSuccess']['Properties']
        self.assertEqual(heartbeat['Period'],86400)
        self.assertEqual(heartbeat['EvaluationPeriods'],5)
        self.assertEqual(heartbeat['DatapointsToAlarm'],5)
        self.assertGreater(heartbeat['Period']*heartbeat['EvaluationPeriods'],4*86400)
        self.assertLessEqual(heartbeat['Period']*heartbeat['EvaluationPeriods'],7*86400)
        self.assertEqual(resources['Workgroup']['Properties']['WorkGroupConfiguration']['BytesScannedCutoffPerQuery'],104857600)
        permissions=resources['PipelineRole']['Properties']['Policies'][0]['PolicyDocument']['Statement']
        for statement in permissions:
            self.assertNotIn('*',statement['Resource'])
            self.assertFalse(any(action.endswith(':*') for action in statement['Action']))
            self.assertFalse(any('Delete' in action for action in statement['Action']))
        self.assertNotIn('AWS::S3::Bucket',[r['Type'] for r in resources.values()])


if __name__=='__main__':unittest.main()
