"""Explicitly gated deployment. Defaults to an offline plan, never to deployment."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def schedule_state(previous=None, requested=None):
    value = requested if requested is not None else (previous or 'DISABLED')
    if value not in ('DISABLED', 'ENABLED'):
        raise ValueError('Invalid schedule state')
    return value


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--approved',action='store_true',help='Only use after owner approval of resource creation and costs')
    parser.add_argument('--artifact',type=Path)
    parser.add_argument('--alert-email',default='')
    parser.add_argument('--profile',default='commodity-dev')
    parser.add_argument('--region',default='ap-southeast-2')
    parser.add_argument('--schedule-state',choices=['DISABLED','ENABLED'],default=None,help='Explicitly change schedule state only when separately approved; updates otherwise preserve it')
    parser.add_argument('--execute-change-set',help='Execute a previously reviewed change-set ARN, only with --approved')
    args=parser.parse_args()
    if not args.approved:
        print('OFFLINE PLAN ONLY: standard SecureString parameter, private code upload, CloudFormation change set.')
        print('No AWS API calls made. Owner approval is required before --approved.')
        return
    import boto3
    from botocore.exceptions import ClientError
    session=boto3.Session(profile_name=args.profile,region_name=args.region)
    cfn=session.client('cloudformation')
    stack='commodity-intelligence-platform'
    # Never upgrade the account or assume that a paid-plan balance implies approval.
    state=session.client('freetier').get_account_plan_state()
    if state.get('accountPlanType')!='FREE' or state.get('accountPlanStatus')!='ACTIVE':
        raise RuntimeError('Account plan changed; renew cost approval before proceeding')
    if state.get('accountPlanRemainingCredits',{}).get('amount',0)<5:
        raise RuntimeError('Less than USD 5 of plan credits remains; renew cost approval')
    if args.execute_change_set:
        description=cfn.describe_change_set(ChangeSetName=args.execute_change_set,StackName=stack)
        if description['Status']!='CREATE_COMPLETE' or description['ExecutionStatus']!='AVAILABLE':
            raise RuntimeError('Change set is not available for execution')
        cfn.execute_change_set(ChangeSetName=args.execute_change_set,StackName=stack)
        print('Change-set execution requested; wait for stack completion and inspect failures before invocation.')
        return
    if not args.artifact or not args.artifact.is_file():
        raise ValueError('--artifact must identify a tested ZIP')
    if not args.alert_email:
        raise ValueError('--alert-email is required so failure notifications can be confirmed')
    config=json.loads((ROOT/'config/aws_config.json').read_text())
    bucket=config['bucket_name'];s3=session.client('s3')
    if not all(s3.get_public_access_block(Bucket=bucket)['PublicAccessBlockConfiguration'].values()):
        raise RuntimeError('Data bucket must block public access')
    if s3.get_bucket_location(Bucket=bucket)['LocationConstraint']!=args.region:
        raise RuntimeError('Bucket region mismatch')
    from dotenv import dotenv_values
    import os
    key=os.environ.get('FRED_API_KEY') or dotenv_values(ROOT/'.env').get('FRED_API_KEY')
    if not key: raise RuntimeError('Local FRED key missing; do not pass secrets as command arguments')
    ssm=session.client('ssm');parameter='/commodity-intelligence/fred-api-key'
    try:
        existing=ssm.get_parameter(Name=parameter,WithDecryption=True)['Parameter']
        import hmac
        if existing['Type']!='SecureString' or not hmac.compare_digest(existing['Value'],key):
            raise RuntimeError('Existing secret differs; preserving it pending separate approval')
    except ClientError as error:
        if error.response['Error']['Code']!='ParameterNotFound':raise
        ssm.put_parameter(Name=parameter,Value=key,Type='SecureString',Tier='Standard',Overwrite=False,
            Description='Private FRED API credential for commodity pipeline')
    # Key stays in memory; neither its value nor the parameter response is printed.
    content=args.artifact.read_bytes();digest=hashlib.sha256(content).hexdigest()
    artifact_key=f'artifacts/{digest}.zip'
    try:
        metadata=s3.head_object(Bucket=bucket,Key=artifact_key)
        if metadata.get('Metadata',{}).get('sha256')!=digest:raise RuntimeError('Conflicting artifact metadata')
    except ClientError as error:
        if error.response['Error']['Code'] not in ('404','NoSuchKey','NotFound'):raise
        s3.put_object(Bucket=bucket,Key=artifact_key,Body=content,IfNoneMatch='*',ServerSideEncryption='AES256',
            Metadata={'sha256':digest},ChecksumSHA256=base64.b64encode(bytes.fromhex(digest)).decode())
    kind='CREATE'
    previous_schedule = None
    try:
        previous_stack = cfn.describe_stacks(StackName=stack)['Stacks'][0]
        previous_schedule = next(p['ParameterValue'] for p in previous_stack['Parameters'] if p['ParameterKey']=='ScheduleState')
        kind='UPDATE'
    except ClientError as error:
        if error.response['Error']['Code']!='ValidationError':raise
    parameters={'DataBucket':bucket,'ArtifactBucket':bucket,'ArtifactKey':artifact_key,
        'FredParameterName':parameter,'AlertEmail':args.alert_email,'ScheduleState':schedule_state(previous_schedule,args.schedule_state)}
    name=f'local-review-{int(time.time())}'
    result=cfn.create_change_set(StackName=stack,ChangeSetName=name,ChangeSetType=kind,
        TemplateBody=(ROOT/'infrastructure/platform.template.json').read_text(),Capabilities=['CAPABILITY_IAM'],
        Parameters=[{'ParameterKey':k,'ParameterValue':v} for k,v in parameters.items()],
        Tags=[{'Key':'Project','Value':'commodity-intelligence'}])
    print(json.dumps({'change_set':result['Id'],'status':'PREPARED_NOT_EXECUTED','artifact_sha256':digest}))
    print('Review the change set before execution. Requested schedule state: '+parameters['ScheduleState'])


if __name__=='__main__':main()
