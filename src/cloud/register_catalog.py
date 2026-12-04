"""Register only published, complete snapshots; no crawler or ETL job is needed."""
import copy
import json
import os
from pathlib import Path


def register_snapshot(session, bucket, run_id, manifest, gold_enabled):
    if manifest.get('status') != 'COMPLETE' or manifest.get('run_id') != run_id:
        raise RuntimeError('Catalog registration requires a complete matching manifest')
    database = os.environ.get('GLUE_DATABASE')
    if not database:
        raise RuntimeError('GLUE_DATABASE is required when catalog registration is enabled')
    glue = session.client('glue')
    config = json.loads((Path(__file__).resolve().parents[2]/'config/aws_config.json').read_text())
    tables = [('commodity_silver', 'silver')]
    if gold_enabled: tables.append(('commodity_gold', 'gold'))
    for table, layer in tables:
        descriptor = copy.deepcopy(glue.get_table(DatabaseName=database, Name=table)['Table']['StorageDescriptor'])
        descriptor['Location'] = f"s3://{bucket}/{config['prefixes'][layer]}/run_id={run_id}/"
        # Gold directory also contains JSON: the table reads only its Parquet subdirectory.
        if layer == 'gold': descriptor['Location'] += 'parquet/'
        partition = {'Values':[run_id], 'StorageDescriptor':descriptor}
        result = glue.batch_create_partition(DatabaseName=database, TableName=table, PartitionInputList=[partition])
        for error in result.get('Errors', []):
            if error['ErrorDetail']['ErrorCode'] != 'AlreadyExistsException':
                raise RuntimeError('Glue partition registration failed')
            existing = glue.get_partition(DatabaseName=database, TableName=table, PartitionValues=[run_id])['Partition']
            if existing['StorageDescriptor']['Location'] != descriptor['Location']:
                raise RuntimeError('Existing catalog partition has a conflicting location')
