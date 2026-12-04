"""Generate reviewable CloudFormation JSON; this command never calls AWS."""
import json
from pathlib import Path


def sub(value): return {'Fn::Sub':value}
def ref(value): return {'Ref':value}
def arn(value): return {'Fn::GetAtt':[value,'Arn']}
def statement(actions, resources, **extra):
    return {'Effect':'Allow','Action':actions,'Resource':resources,**extra}
def trust(service, condition=None):
    s={'Effect':'Allow','Principal':{'Service':service},'Action':'sts:AssumeRole'}
    if condition: s['Condition']=condition
    return {'Version':'2012-10-17','Statement':[s]}
def policy(statements): return {'Version':'2012-10-17','Statement':statements}


def build():
    resources={}
    def add(name, kind, props, **extra): resources[name]={'Type':kind,'Properties':props,**extra}
    function='commodity-intelligence-pipeline'
    add('LogGroup','AWS::Logs::LogGroup',{'LogGroupName':f'/aws/lambda/{function}','RetentionInDays':14},DeletionPolicy='Retain',UpdateReplacePolicy='Retain')
    add('Alerts','AWS::SNS::Topic',{'TopicName':'commodity-intelligence-alerts'})
    add('AlertSubscription','AWS::SNS::Subscription',{'Protocol':'email','Endpoint':ref('AlertEmail'),'TopicArn':ref('Alerts')},Condition='HasAlertEmail')
    add('AlertPolicy','AWS::SNS::TopicPolicy',{'Topics':[ref('Alerts')],'PolicyDocument':policy([
        {'Effect':'Allow','Principal':{'Service':'cloudwatch.amazonaws.com'},'Action':'sns:Publish',
         'Resource':ref('Alerts'),'Condition':{'StringEquals':{'aws:SourceAccount':ref('AWS::AccountId')},
         'ArnLike':{'aws:SourceArn':sub('arn:${AWS::Partition}:cloudwatch:${AWS::Region}:${AWS::AccountId}:alarm:commodity-*')}}}])})
    add('ScheduleDLQ','AWS::SQS::Queue',{'QueueName':'commodity-scheduler-dlq','SqsManagedSseEnabled':True,'MessageRetentionPeriod':1209600})
    tables=[sub('arn:${AWS::Partition}:glue:${AWS::Region}:${AWS::AccountId}:table/commodity_intelligence/'+x) for x in ['commodity_silver','commodity_gold']]
    ancestors=[sub('arn:${AWS::Partition}:glue:${AWS::Region}:${AWS::AccountId}:catalog'),sub('arn:${AWS::Partition}:glue:${AWS::Region}:${AWS::AccountId}:database/commodity_intelligence')]
    object_arns=[sub('arn:${AWS::Partition}:s3:::${DataBucket}/'+prefix+'/*') for prefix in ['bronze','silver','gold','reports']]
    add('PipelineRole','AWS::IAM::Role',{'AssumeRolePolicyDocument':trust('lambda.amazonaws.com'),
        'Policies':[{'PolicyName':'PipelineScopedAccess','PolicyDocument':policy([
            statement(['logs:CreateLogStream','logs:PutLogEvents'],[sub('arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/'+function+':*')]),
            statement(['s3:GetObject','s3:PutObject'],object_arns),
            statement(['s3:ListBucket'],[sub('arn:${AWS::Partition}:s3:::${DataBucket}')],Condition={'StringLike':{'s3:prefix':[x+'/*' for x in ['bronze','silver','gold','reports']]}}),
            statement(['ssm:GetParameter'],[sub('arn:${AWS::Partition}:ssm:${AWS::Region}:${AWS::AccountId}:parameter${FredParameterName}')]),
            statement(['glue:GetTable','glue:GetPartition','glue:BatchCreatePartition'],ancestors+tables),
            statement(['sns:Publish'],[ref('Alerts')])])}]})
    add('Pipeline','AWS::Lambda::Function',{'FunctionName':function,'Description':'Private FRED commodity Bronze/Silver/Gold pipeline',
        'Runtime':'python3.12','Architectures':['arm64'],'Handler':'lambda_function.lambda_handler',
        'Role':arn('PipelineRole'),'MemorySize':2048,'Timeout':600,'EphemeralStorage':{'Size':512},
        'Code':{'S3Bucket':ref('ArtifactBucket'),'S3Key':ref('ArtifactKey')},
        'Environment':{'Variables':{'DATA_BUCKET':ref('DataBucket'),'FRED_API_KEY_PARAMETER':ref('FredParameterName'),'ENABLE_GOLD':'true','ENABLE_CATALOG':'true','GLUE_DATABASE':'commodity_intelligence'}},
        'Tags':[{'Key':'Project','Value':'commodity-intelligence'}]},DependsOn=['LogGroup','SilverTable','GoldTable'])
    add('AsyncConfig','AWS::Lambda::EventInvokeConfig',{'FunctionName':ref('Pipeline'),'Qualifier':'$LATEST','MaximumRetryAttempts':0,'MaximumEventAgeInSeconds':3600,'DestinationConfig':{'OnFailure':{'Destination':ref('Alerts')}}})
    add('ScheduleGroup','AWS::Scheduler::ScheduleGroup',{'Name':'commodity-intelligence'})
    add('SchedulerRole','AWS::IAM::Role',{'AssumeRolePolicyDocument':trust('scheduler.amazonaws.com',{
        'StringEquals':{'aws:SourceAccount':ref('AWS::AccountId')},'ArnEquals':{'aws:SourceArn':arn('ScheduleGroup')}}),
        'Policies':[{'PolicyName':'InvokeOnlyCommodityPipeline','PolicyDocument':policy([
            statement(['lambda:InvokeFunction'],[arn('Pipeline')]),statement(['sqs:SendMessage'],[arn('ScheduleDLQ')])])}]})
    add('Schedule','AWS::Scheduler::Schedule',{'Name':'commodity-daily-perth','GroupName':ref('ScheduleGroup'),
        'Description':'Monthly-source refresh on Monday and Thursday at 08:00 Perth',
        'ScheduleExpression':'cron(0 8 ? * MON,THU *)','ScheduleExpressionTimezone':'Australia/Perth','FlexibleTimeWindow':{'Mode':'OFF'},
        'State':ref('ScheduleState'),'Target':{'Arn':arn('Pipeline'),'RoleArn':arn('SchedulerRole'),'Input':json.dumps({'trigger':'scheduler','scheduled_time':'<aws.scheduler.scheduled-time>','execution_id':'<aws.scheduler.execution-id>'}),
            'RetryPolicy':{'MaximumEventAgeInSeconds':3600,'MaximumRetryAttempts':0},'DeadLetterConfig':{'Arn':arn('ScheduleDLQ')}}})
    add('Database','AWS::Glue::Database',{'CatalogId':ref('AWS::AccountId'),'DatabaseInput':{'Name':'commodity_intelligence','Description':'Private, validated commodity snapshots'}})
    silver=[('observation_date','timestamp'),('commodity','string'),('series_id','string'),('category','string'),('price','double'),('currency','string'),('unit','string'),('source','string'),('vintage_start','timestamp'),('vintage_end','timestamp'),('ingested_at','timestamp'),('run_id','string')]
    gold=[silver[i] for i in [0,1,2,3,4,5,6,7,11]]+[(name,'double') for name in ['mom_pct','yoy_pct','price_index','moving_average_12m','volatility_12m_pct']]
    for logical, name, layer, columns in [('SilverTable','commodity_silver','silver',silver),('GoldTable','commodity_gold','gold',gold)]:
        add(logical,'AWS::Glue::Table',{'CatalogId':ref('AWS::AccountId'),'DatabaseName':ref('Database'),
            'TableInput':{'Name':name,'TableType':'EXTERNAL_TABLE','Parameters':{'classification':'parquet','EXTERNAL':'TRUE'},
                'PartitionKeys':[{'Name':'snapshot_id','Type':'string'}],
                'StorageDescriptor':{'Columns':[{'Name':n,'Type':t} for n,t in columns],
                    'Location':sub('s3://${DataBucket}/'+layer+'/'),
                    'InputFormat':'org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat',
                    'OutputFormat':'org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat',
                    'SerdeInfo':{'SerializationLibrary':'org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe'}}}})
    add('Workgroup','AWS::Athena::WorkGroup',{'Name':'commodity-executive','State':'ENABLED','RecursiveDeleteOption':False,
        'WorkGroupConfiguration':{'EnforceWorkGroupConfiguration':True,'PublishCloudWatchMetricsEnabled':True,
            'BytesScannedCutoffPerQuery':104857600,'EngineVersion':{'SelectedEngineVersion':'Athena engine version 3'},
            'ResultConfiguration':{'OutputLocation':sub('s3://${DataBucket}/athena-results/'),
                'ExpectedBucketOwner':ref('AWS::AccountId'),'EncryptionConfiguration':{'EncryptionOption':'SSE_S3'}}}})
    def alarm(name, metric, namespace, threshold, period=300, statistic='Sum',dimensions=None,comparison='GreaterThanOrEqualToThreshold',missing='notBreaching',evaluation=1,**extra):
        add(name,'AWS::CloudWatch::Alarm',{'AlarmName':'commodity-'+name.lower(),'AlarmDescription':name+' for commodity pipeline',
            'Namespace':namespace,'MetricName':metric,'Dimensions':dimensions or [{'Name':'FunctionName','Value':ref('Pipeline')}],
            'Statistic':statistic,'Period':period,'EvaluationPeriods':evaluation,'Threshold':threshold,
            'ComparisonOperator':comparison,'TreatMissingData':missing,'AlarmActions':[ref('Alerts')],**extra})
    alarm('ExecutionErrors','Errors','AWS/Lambda',1)
    alarm('Throttles','Throttles','AWS/Lambda',1)
    alarm('SlowExecution','Duration','AWS/Lambda',540000,statistic='Maximum')
    alarm('DroppedEvents','AsyncEventsDropped','AWS/Lambda',1)
    alarm('DestinationErrors','DestinationDeliveryFailures','AWS/Lambda',1)
    alarm('ScheduleDeliveryFailure','ApproximateNumberOfMessagesVisible','AWS/SQS',1,statistic='Maximum',dimensions=[{'Name':'QueueName','Value':{'Fn::GetAtt':['ScheduleDLQ','QueueName']}}])
    alarm('MissingSuccess','PipelineSuccess','CommodityIntelligence',1,period=86400,comparison='LessThanThreshold',missing='breaching',evaluation=5,DatapointsToAlarm=5,ActionsEnabled={'Fn::If':['ScheduleEnabled',True,False]})
    resources['MissingSuccess']['Properties']['AlarmDescription'] = 'No published success in five daily periods; expected refresh Monday/Thursday 08:00 Perth'
    # Analyst policy is an output file for review, not attached to any user by this stack.
    analyst=policy([
        statement(['athena:StartQueryExecution','athena:GetQueryExecution','athena:GetQueryResults','athena:StopQueryExecution','athena:GetWorkGroup'],[sub('arn:${AWS::Partition}:athena:${AWS::Region}:${AWS::AccountId}:workgroup/commodity-executive')]),
        statement(['glue:GetDatabase','glue:GetTable','glue:GetPartitions','glue:GetPartition'],ancestors+tables),
        statement(['s3:GetBucketLocation'],[sub('arn:${AWS::Partition}:s3:::${DataBucket}')]),
        statement(['s3:ListBucket'],[sub('arn:${AWS::Partition}:s3:::${DataBucket}')],Condition={'StringLike':{'s3:prefix':['silver/*','gold/*','reports/*','athena-results/*']}}),
        statement(['s3:GetObject'],[sub('arn:${AWS::Partition}:s3:::${DataBucket}/'+x+'/*') for x in ['silver','gold','reports','athena-results']]),
        statement(['s3:PutObject','s3:AbortMultipartUpload','s3:ListMultipartUploadParts'],[sub('arn:${AWS::Partition}:s3:::${DataBucket}/athena-results/*')])])
    add('AnalystPolicy','AWS::IAM::ManagedPolicy',{'Description':'Read private commodity datasets and query only the capped Athena workgroup; not automatically attached','PolicyDocument':analyst})
    return {'AWSTemplateFormatVersion':'2010-09-09','Description':'Private commodity platform; twice-weekly refresh with five-day heartbeat',
        'Parameters':{'DataBucket':{'Type':'String','Default':'your-private-commodity-bucket'},
            'ArtifactBucket':{'Type':'String','Default':'your-private-commodity-bucket'},
            'ArtifactKey':{'Type':'String','AllowedPattern':'artifacts/[a-zA-Z0-9./_-]+'},
            'FredParameterName':{'Type':'String','Default':'/commodity-intelligence/fred-api-key','AllowedPattern':'/[a-zA-Z0-9/_-]+'},
            'AlertEmail':{'Type':'String','Default':''},
            'ScheduleState':{'Type':'String','Default':'DISABLED','AllowedValues':['DISABLED','ENABLED']}},
        'Conditions':{'HasAlertEmail':{'Fn::Not':[{'Fn::Equals':[ref('AlertEmail'),'']}]},'ScheduleEnabled':{'Fn::Equals':[ref('ScheduleState'),'ENABLED']}},
        'Resources':resources,
        'Outputs':{'FunctionName':{'Value':ref('Pipeline')},'WorkgroupName':{'Value':ref('Workgroup')},'AlertTopicArn':{'Value':ref('Alerts')},'AnalystPolicyArn':{'Value':ref('AnalystPolicy')}}}


if __name__=='__main__':
    target=Path(__file__).with_name('platform.template.json')
    target.write_text(json.dumps(build(),indent=2)+'\n')
    print('Prepared',target.name)
