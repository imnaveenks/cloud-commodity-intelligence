"""Lambda entry point with isolated storage, secret retrieval and safe telemetry."""
import json
import os
from pathlib import Path
import tempfile
import time

from src.run_pipeline import main


def load_api_key():
    parameter = os.environ.get('FRED_API_KEY_PARAMETER')
    if parameter:
        import boto3
        response = boto3.client('ssm').get_parameter(Name=parameter, WithDecryption=True)['Parameter']
        if response.get('Type') != 'SecureString':
            raise RuntimeError('FRED parameter must be a SecureString')
        key = response['Value']
    else:
        key = os.environ.get('FRED_API_KEY')
    if not key or not key.strip():
        raise RuntimeError('FRED API key is required')
    return key


def emit_success():
    name = os.environ.get('AWS_LAMBDA_FUNCTION_NAME')
    if name:
        print(json.dumps({'_aws':{'Timestamp':int(time.time()*1000),
            'CloudWatchMetrics':[{'Namespace':'CommodityIntelligence',
                'Dimensions':[['FunctionName']], 'Metrics':[{'Name':'PipelineSuccess','Unit':'Count'}]}]},
            'FunctionName':name,'PipelineSuccess':1}))


def lambda_handler(event, context):
    event = {} if event is None else event
    if not isinstance(event, dict):
        raise ValueError('Event must be a JSON object')
    action = event.get('action', 'run')
    if action == 'healthcheck':
        import boto3, numpy, pandas, pyarrow, requests, sqlite3
        return {'status':'IMPORTS_OK','versions':{
            'pandas':pandas.__version__,'pyarrow':pyarrow.__version__,
            'numpy':numpy.__version__,'boto3':boto3.__version__,
            'requests':requests.__version__,'sqlite':sqlite3.sqlite_version}}
    if action != 'run':
        raise ValueError('Unsupported action')
    if event.get('trigger') == 'scheduler':
        print(json.dumps({'event':'scheduled_invocation',
            'scheduled_time':event.get('scheduled_time'),
            'execution_id':event.get('execution_id')}))
    local_only = event.get('local_only', False)
    if type(local_only) is not bool:
        raise ValueError('local_only must be a boolean')
    previous = {key:os.environ.get(key) for key in ('PIPELINE_WORK_DIR','FRED_API_KEY')}
    try:
        os.environ['FRED_API_KEY'] = load_api_key()
        with tempfile.TemporaryDirectory(prefix='commodity-', dir='/tmp') as scratch:
            os.environ['PIPELINE_WORK_DIR'] = str(Path(scratch).resolve())
            try:
                result = main(local_only=local_only)
            except SystemExit as error:
                raise RuntimeError("Pipeline stage failed") from None
            if not local_only: emit_success()
            return result
    finally:
        for key, value in previous.items():
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
