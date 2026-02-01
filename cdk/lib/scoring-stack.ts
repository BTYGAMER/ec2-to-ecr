import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as subs from 'aws-cdk-lib/aws-sns-subscriptions';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';

export class ScoringFanoutStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // -------- Parameters --------
    const ecrImageUri = new cdk.CfnParameter(this, 'EcrImageUri', { type: 'String' });
    const submissionApiBaseUrl = new cdk.CfnParameter(this, 'SubmissionApiBaseUrl', { type: 'String' });

    const auth0Domain = new cdk.CfnParameter(this, 'Auth0Domain', { type: 'String' });
    const auth0ClientId = new cdk.CfnParameter(this, 'Auth0ClientId', { type: 'String' });
    const auth0ClientSecret = new cdk.CfnParameter(this, 'Auth0ClientSecret', { type: 'String', noEcho: true });
    const auth0Audience = new cdk.CfnParameter(this, 'Auth0Audience', { type: 'String' });

    const challengeIdsParam = new cdk.CfnParameter(this, 'ChallengeIds', {
      type: 'String',
      description: 'Comma-separated challenge IDs (e.g., mm-a,mm-b)'
    });

    const challengeIds = cdk.Fn.split(',', challengeIdsParam.valueAsString);

    // -------- VPC + ECS --------
    const vpc = new ec2.Vpc(this, 'ScoringVpc', {
      maxAzs: 2,
      natGateways: 1,
    });

    const cluster = new ecs.Cluster(this, 'ScoringCluster', { vpc });

    const taskRole = new iam.Role(this, 'ScorerTaskRole', {
      assumedBy: new iam.ServicePrincipal('ecs-tasks.amazonaws.com')
    });

    // Let scorer call Submission API if it needs to. For AWS calls, attach least privilege here.
    taskRole.addToPolicy(new iam.PolicyStatement({
      actions: ['logs:CreateLogStream', 'logs:PutLogEvents', 'logs:CreateLogGroup'],
      resources: ['*'],
    }));

    const taskDef = new ecs.FargateTaskDefinition(this, 'ScorerTaskDef', {
      cpu: 1024,
      memoryLimitMiB: 2048,
      taskRole,
    });

    taskDef.addContainer('scorer', {
      image: ecs.ContainerImage.fromRegistry(ecrImageUri.valueAsString),
      logging: ecs.LogDrivers.awsLogs({ streamPrefix: 'scorer' }),
    });

    const sg = new ec2.SecurityGroup(this, 'ScoringTasksSg', { vpc, allowAllOutbound: true });

    // -------- Fan-out plumbing: SNS + per-challenge SQS --------
    const topic = new sns.Topic(this, 'ScoringFanoutTopic');

    // DLQ for Router Lambda async failures
    const routerDlq = new sqs.Queue(this, 'RouterDlq', {
      retentionPeriod: cdk.Duration.days(14),
    });

    // Router Lambda
    const routerFn = new lambda.Function(this, 'RouterLambda', {
      runtime: lambda.Runtime.PYTHON_3_11,
      code: lambda.Code.fromAsset('../lambdas', {
        bundling: {
          image: lambda.Runtime.PYTHON_3_11.bundlingImage,
          command: [
            'bash','-lc',
            'cp -r . /asset-output && pip install -r /asset-output/requirements.txt -t /asset-output'
          ],
        },
      }),
      handler: 'router/handler.handler',
      timeout: cdk.Duration.seconds(30),
      environment: {
        FANOUT_TOPIC_ARN: topic.topicArn,
      },
      deadLetterQueueEnabled: true,
      deadLetterQueue: routerDlq,
    });

    topic.grantPublish(routerFn);

    // NOTE: MSK event source mapping is environment-specific and intentionally not created here.

    // -------- Completion Lambda + EventBridge --------
    const completionDlq = new sqs.Queue(this, 'CompletionDlq', { retentionPeriod: cdk.Duration.days(14) });

    const completionFn = new lambda.Function(this, 'CompletionLambda', {
      runtime: lambda.Runtime.PYTHON_3_11,
      code: lambda.Code.fromAsset('../lambdas', {
        bundling: {
          image: lambda.Runtime.PYTHON_3_11.bundlingImage,
          command: [
            'bash','-lc',
            'cp -r . /asset-output && pip install -r /asset-output/requirements.txt -t /asset-output'
          ],
        },
      }),
      handler: 'completion/handler.handler',
      timeout: cdk.Duration.seconds(30),
      environment: {
        SUBMISSION_API_BASE_URL: submissionApiBaseUrl.valueAsString,
        AUTH0_DOMAIN: auth0Domain.valueAsString,
        AUTH0_CLIENT_ID: auth0ClientId.valueAsString,
        AUTH0_CLIENT_SECRET: auth0ClientSecret.valueAsString,
        AUTH0_AUDIENCE: auth0Audience.valueAsString,
      },
    });

    // Let completion lambda describe tasks
    completionFn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['ecs:DescribeTasks'],
      resources: ['*'],
    }));

    // EventBridge rule for ECS task stop events
    const rule = new events.Rule(this, 'EcsTaskStoppedRule', {
      eventPattern: {
        source: ['aws.ecs'],
        detailType: ['ECS Task State Change'],
        detail: {
          clusterArn: [cluster.clusterArn],
          lastStatus: ['STOPPED'],
        },
      },
    });

    rule.addTarget(new targets.LambdaFunction(completionFn, {
      deadLetterQueue: completionDlq,
      retryAttempts: 2,
      maxEventAge: cdk.Duration.hours(2),
    }));

    // -------- Per-challenge queues + challenge lambdas --------
    const queues: { [key: string]: sqs.Queue } = {};

    for (const cid of challengeIds) {
      const dlq = new sqs.Queue(this, `ChallengeDlq-${cid}`, {
        retentionPeriod: cdk.Duration.days(14),
      });

      const q = new sqs.Queue(this, `ChallengeQueue-${cid}`, {
        visibilityTimeout: cdk.Duration.minutes(15),
        deadLetterQueue: { queue: dlq, maxReceiveCount: 3 },
      });
      queues[cid] = q;

      // SNS subscription filter so only messages for this challenge land in this queue
      topic.addSubscription(new subs.SqsSubscription(q, {
        filterPolicy: {
          challenge_id: sns.SubscriptionFilter.stringFilter({ allowlist: [cid] }),
        },
      }));

      const fn = new lambda.Function(this, `ChallengeLambda-${cid}`, {
        runtime: lambda.Runtime.PYTHON_3_11,
        code: lambda.Code.fromAsset('../lambdas', {
          bundling: {
            image: lambda.Runtime.PYTHON_3_11.bundlingImage,
            command: [
              'bash','-lc',
              'cp -r . /asset-output && pip install -r /asset-output/requirements.txt -t /asset-output'
            ],
          },
        }),
        handler: 'challenge_handler/handler.handler',
        timeout: cdk.Duration.minutes(5),
        environment: {
          CHALLENGE_ID: cid,
          ECS_CLUSTER_ARN: cluster.clusterArn,
          ECS_TASK_DEF_ARN: taskDef.taskDefinitionArn,
          ECS_SUBNETS: cdk.Fn.join(',', vpc.privateSubnets.map(s => s.subnetId)),
          ECS_SECURITY_GROUPS: sg.securityGroupId,
          ECS_ASSIGN_PUBLIC_IP: 'DISABLED',
          SUBMISSION_API_BASE_URL: submissionApiBaseUrl.valueAsString,
          AUTH0_DOMAIN: auth0Domain.valueAsString,
          AUTH0_CLIENT_ID: auth0ClientId.valueAsString,
          AUTH0_CLIENT_SECRET: auth0ClientSecret.valueAsString,
          AUTH0_AUDIENCE: auth0Audience.valueAsString,
        },
      });

      // Permissions: SSM, ECS RunTask, PassRole
      fn.addToRolePolicy(new iam.PolicyStatement({
        actions: ['ssm:GetParameter'],
        resources: ['*'], // tighten by ARN pattern in your env
      }));
      fn.addToRolePolicy(new iam.PolicyStatement({
        actions: ['ecs:RunTask'],
        resources: [taskDef.taskDefinitionArn],
      }));
      fn.addToRolePolicy(new iam.PolicyStatement({
        actions: ['iam:PassRole'],
        resources: [taskRole.roleArn],
      }));

      // Allow to run tasks in the cluster
      fn.addToRolePolicy(new iam.PolicyStatement({
        actions: ['ecs:RunTask', 'ecs:DescribeTasks'],
        resources: ['*'],
      }));

      fn.addEventSource(new lambdaEventSources.SqsEventSource(q, {
        batchSize: 10,
        maxBatchingWindow: cdk.Duration.seconds(5),
      }));
    }

    new cdk.CfnOutput(this, 'FanoutTopicArn', { value: topic.topicArn });
    new cdk.CfnOutput(this, 'RouterLambdaName', { value: routerFn.functionName });
    new cdk.CfnOutput(this, 'EcsClusterArn', { value: cluster.clusterArn });
    new cdk.CfnOutput(this, 'TaskDefinitionArn', { value: taskDef.taskDefinitionArn });
  }
}
