import * as cdk from "aws-cdk-lib";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as ecr from "aws-cdk-lib/aws-ecr";
import * as ecs from "aws-cdk-lib/aws-ecs";
import * as elbv2 from "aws-cdk-lib/aws-elasticloadbalancingv2";
import * as events from "aws-cdk-lib/aws-events";
import * as targets from "aws-cdk-lib/aws-events-targets";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as lambdaEventSources from "aws-cdk-lib/aws-lambda-event-sources";
import * as logs from "aws-cdk-lib/aws-logs";
import * as scheduler from "aws-cdk-lib/aws-scheduler";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import * as sns from "aws-cdk-lib/aws-sns";
import * as sqs from "aws-cdk-lib/aws-sqs";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as sfnTasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import { Construct } from "constructs";

import type { FrostlineEnvConfig } from "./config";
import type { FrostlineNetworkDataStack } from "./network-data-stack";

export interface FrostlineComputeEventsStackProps extends cdk.StackProps {
  config: FrostlineEnvConfig;
  networkData: FrostlineNetworkDataStack;
}

export class FrostlineComputeEventsStack extends cdk.Stack {
  public readonly ecsCluster: ecs.Cluster;
  public readonly apiTaskDefinition: ecs.FargateTaskDefinition;
  public readonly apiExecutionRole: iam.Role;
  public readonly apiTaskRole: iam.Role;
  public readonly apiService: ecs.FargateService;
  public readonly apiLoadBalancer: elbv2.ApplicationLoadBalancer;
  public readonly eventBus: events.EventBus;
  public readonly eventsDlq: sqs.Queue;
  public readonly riskReassessmentQueue: sqs.Queue;
  public readonly riskReassessmentDlq: sqs.Queue;
  public readonly weatherWorkerFn: lambda.DockerImageFunction;
  public readonly outboxRelayFn: lambda.DockerImageFunction;
  public readonly eventProcessorFn: lambda.DockerImageFunction;
  public readonly districtAlertsTopic: sns.Topic;
  public readonly sreAlarmsTopic: sns.Topic;
  public readonly emergencyEscalationWorkflow: sfn.StateMachine;

  constructor(scope: Construct, id: string, props: FrostlineComputeEventsStackProps) {
    super(scope, id, props);
    const { config, networkData } = props;
    const isProd = config.envName === "production";

    // Immutable SG references prevent cross-stack SG rule mutations (rules are owned by NetworkDataStack)
    const albSg = ec2.SecurityGroup.fromSecurityGroupId(
      this,
      "ImportedAlbSg",
      networkData.albSecurityGroup.securityGroupId,
      { mutable: false }
    );
    const apiSg = ec2.SecurityGroup.fromSecurityGroupId(
      this,
      "ImportedApiSg",
      networkData.apiSecurityGroup.securityGroupId,
      { mutable: false }
    );
    const workerSg = ec2.SecurityGroup.fromSecurityGroupId(
      this,
      "ImportedWorkerSg",
      networkData.workerSecurityGroup.securityGroupId,
      { mutable: false }
    );
    // Non-mutating references prevent cross-stack KMS/ECR resource-policy cycles
    const importedJwtSecret = secretsmanager.Secret.fromSecretCompleteArn(
      this,
      "ImportedJwtSecret",
      networkData.jwtSecret.secretArn
    );
    const importedSchedulerTokenSecret = secretsmanager.Secret.fromSecretCompleteArn(
      this,
      "ImportedSchedulerTokenSecret",
      networkData.schedulerTokenSecret.secretArn
    );
    const importedWorkerRepo = ecr.Repository.fromRepositoryAttributes(this, "ImportedWorkerRepo", {
      repositoryArn: networkData.workerRepository.repositoryArn,
      repositoryName: networkData.workerRepository.repositoryName,
    });

    // 1. Custom EventBridge Bus & KMS-Encrypted SQS Queues + DLQs
    this.eventBus = new events.EventBus(this, "FrostlineEventBus", {
      eventBusName: `frostline-events-${config.envName}`,
    });

    this.eventsDlq = new sqs.Queue(this, "EventsDlq", {
      queueName: `frostline-events-dlq-${config.envName}`,
      encryption: sqs.QueueEncryption.KMS,
      encryptionMasterKey: networkData.kmsKey,
      enforceSSL: true,
      retentionPeriod: cdk.Duration.days(14),
    });

    this.riskReassessmentDlq = new sqs.Queue(this, "RiskReassessmentDlq", {
      queueName: `frostline-risk-reassessment-dlq-${config.envName}`,
      encryption: sqs.QueueEncryption.KMS,
      encryptionMasterKey: networkData.kmsKey,
      enforceSSL: true,
      retentionPeriod: cdk.Duration.days(14),
    });

    this.riskReassessmentQueue = new sqs.Queue(this, "RiskReassessmentQueue", {
      queueName: `frostline-risk-reassessment-q-${config.envName}`,
      encryption: sqs.QueueEncryption.KMS,
      encryptionMasterKey: networkData.kmsKey,
      enforceSSL: true,
      visibilityTimeout: cdk.Duration.seconds(180),
      deadLetterQueue: {
        queue: this.riskReassessmentDlq,
        maxReceiveCount: 3,
      },
    });

    // 2. KMS-Encrypted SNS Notification Topics
    this.districtAlertsTopic = new sns.Topic(this, "DistrictAlertsTopic", {
      topicName: `frostline-district-alerts-${config.envName}`,
      masterKey: networkData.kmsKey,
    });
    this.sreAlarmsTopic = new sns.Topic(this, "SreAlarmsTopic", {
      topicName: `frostline-sre-alarms-${config.envName}`,
      masterKey: networkData.kmsKey,
    });

    // 3. ECS Fargate API Service + WAFv2-Protected Application Load Balancer
    // (Replaces AWS App Runner which entered maintenance mode on 2026-03-31; see ADR_COMPUTE_APPRUNNER_VS_FARGATE.md)
    this.ecsCluster = new ecs.Cluster(this, "FrostlineEcsCluster", {
      clusterName: `frostline-${config.envName}-cluster`,
      vpc: networkData.vpc,
      containerInsightsV2: ecs.ContainerInsights.ENABLED,
    });

    const apiLogGroup = new logs.LogGroup(this, "ApiLogGroup", {
      logGroupName: `/frostline/${config.envName}/api`,
      retention: isProd ? logs.RetentionDays.THREE_MONTHS : logs.RetentionDays.ONE_MONTH,
      removalPolicy: isProd ? cdk.RemovalPolicy.RETAIN : cdk.RemovalPolicy.DESTROY,
    });

    this.apiExecutionRole = new iam.Role(this, "ApiTaskExecutionRole", {
      assumedBy: new iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
    });
    this.apiExecutionRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "EcrAuthToken",
        actions: ["ecr:GetAuthorizationToken"],
        resources: ["*"],
      })
    );
    this.apiExecutionRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "EcrPullApiRepo",
        actions: [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage",
        ],
        resources: [networkData.apiRepository.repositoryArn],
      })
    );
    this.apiExecutionRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "ApiLogWrite",
        actions: ["logs:CreateLogStream", "logs:PutLogEvents"],
        resources: [`${apiLogGroup.logGroupArn}:*`],
      })
    );
    this.apiExecutionRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "ExecutionSecretsRead",
        actions: ["secretsmanager:GetSecretValue", "kms:Decrypt"],
        resources: [
          networkData.jwtSecret.secretArn,
          networkData.schedulerTokenSecret.secretArn,
          networkData.kmsKey.keyArn,
        ],
      })
    );

    this.apiTaskRole = new iam.Role(this, "ApiTaskRole", {
      assumedBy: new iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
    });
    this.apiTaskRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "PrivateEvidenceBucketAccess",
        actions: ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:PutObjectTagging"],
        resources: [`${networkData.evidenceBucket.bucketArn}/*`],
      })
    );
    this.apiTaskRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "ScopedKmsEvidenceAndSecrets",
        actions: ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey*", "kms:DescribeKey"],
        resources: [networkData.kmsKey.keyArn],
      })
    );
    this.apiTaskRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "ScopedDbSecretRead",
        actions: ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"],
        resources: [networkData.dbSecret.secretArn],
      })
    );
    this.eventBus.grantPutEventsTo(this.apiTaskRole);
    this.apiTaskRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "BedrockConverseReadOnlyInvoke",
        actions: ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
        resources: [`arn:aws:bedrock:${config.region}::foundation-model/*`],
      })
    );

    this.apiTaskDefinition = new ecs.FargateTaskDefinition(this, "FrostlineApiTaskDef", {
      family: `frostline-api-${config.envName}`,
      cpu: isProd ? 1024 : 512,
      memoryLimitMiB: isProd ? 2048 : 1024,
      executionRole: this.apiExecutionRole,
      taskRole: this.apiTaskRole,
    });

    const apiContainer = this.apiTaskDefinition.addContainer("api", {
      image: ecs.ContainerImage.fromRegistry(
        `${networkData.apiRepository.repositoryUri}:${config.apiImageTag}`
      ),
      logging: ecs.LogDrivers.awsLogs({
        streamPrefix: "frostline-api",
        logGroup: apiLogGroup,
      }),
      environment: {
        FROSTLINE_ENV: isProd ? "production" : "staging",
        FROSTLINE_RUNTIME_ROLE: "api",
        AWS_REGION: config.region,
        CORS_ORIGINS: config.corsOrigins,
        BEDROCK_MODEL_ID: config.bedrockModelId,
        FROSTLINE_DB_SECRET_ARN: networkData.dbSecret.secretArn,
        FROSTLINE_MEDIA_STORAGE_BACKEND: "s3",
        FROSTLINE_MEDIA_S3_BUCKET: networkData.evidenceBucket.bucketName,
        FROSTLINE_MEDIA_S3_KMS_KEY_ID: networkData.kmsKey.keyArn,
        FROSTLINE_SCHEDULER_MODE: "external",
        FROSTLINE_WEATHER_SCHEDULER_ENABLED: "false",
        FROSTLINE_EVENTBRIDGE_BUS_NAME: this.eventBus.eventBusName,
        FROSTLINE_CLOUDWATCH_EMF_ENABLED: "true",
        FROSTLINE_TRUSTED_PROXY_HOPS: "1",
      },
      secrets: {
        JWT_SECRET_KEY: ecs.Secret.fromSecretsManager(importedJwtSecret),
        FROSTLINE_SCHEDULER_SHARED_TOKEN: ecs.Secret.fromSecretsManager(
          importedSchedulerTokenSecret
        ),
      },
      healthCheck: {
        command: [
          "CMD-SHELL",
          "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)\" || exit 1",
        ],
        interval: cdk.Duration.seconds(30),
        timeout: cdk.Duration.seconds(5),
        retries: 3,
        startPeriod: cdk.Duration.seconds(20),
      },
    });
    apiContainer.addPortMappings({
      containerPort: 8000,
      protocol: ecs.Protocol.TCP,
    });

    this.apiService = new ecs.FargateService(this, "FrostlineApiService", {
      serviceName: `frostline-api-${config.envName}`,
      cluster: this.ecsCluster,
      taskDefinition: this.apiTaskDefinition,
      desiredCount: isProd ? 2 : 1,
      minHealthyPercent: 100,
      maxHealthyPercent: 200,
      assignPublicIp: false,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
      securityGroups: [apiSg],
      circuitBreaker: { enable: true, rollback: true },
      healthCheckGracePeriod: cdk.Duration.seconds(45),
    });

    const scaling = this.apiService.autoScaleTaskCount({
      minCapacity: isProd ? 2 : 1,
      maxCapacity: isProd ? 6 : 2,
    });
    scaling.scaleOnCpuUtilization("ApiCpuScaling", {
      targetUtilizationPercent: 70,
      scaleInCooldown: cdk.Duration.seconds(120),
      scaleOutCooldown: cdk.Duration.seconds(60),
    });

    this.apiLoadBalancer = new elbv2.ApplicationLoadBalancer(this, "FrostlineApiAlb", {
      loadBalancerName: `frostline-api-${config.envName}-alb`,
      vpc: networkData.vpc,
      internetFacing: true,
      vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
      securityGroup: albSg,
      dropInvalidHeaderFields: true,
    });

    const apiTargetGroup = new elbv2.ApplicationTargetGroup(this, "FrostlineApiTargetGroup", {
      targetGroupName: `frostline-api-${config.envName}-tg`,
      vpc: networkData.vpc,
      port: 8000,
      protocol: elbv2.ApplicationProtocol.HTTP,
      targetType: elbv2.TargetType.IP,
      deregistrationDelay: cdk.Duration.seconds(30),
      healthCheck: {
        path: "/api/v1/ready",
        healthyHttpCodes: "200",
        interval: cdk.Duration.seconds(15),
        timeout: cdk.Duration.seconds(5),
        healthyThresholdCount: 2,
        unhealthyThresholdCount: 3,
      },
    });
    this.apiService.attachToApplicationTargetGroup(apiTargetGroup);

    if (config.acmCertificateArn) {
      this.apiLoadBalancer.addListener("HttpsListener", {
        port: 443,
        protocol: elbv2.ApplicationProtocol.HTTPS,
        certificates: [elbv2.ListenerCertificate.fromArn(config.acmCertificateArn)],
        sslPolicy: elbv2.SslPolicy.RECOMMENDED_TLS,
        defaultTargetGroups: [apiTargetGroup],
      });
      this.apiLoadBalancer.addListener("HttpRedirectListener", {
        port: 80,
        protocol: elbv2.ApplicationProtocol.HTTP,
        defaultAction: elbv2.ListenerAction.redirect({
          protocol: "HTTPS",
          port: "443",
          permanent: true,
        }),
      });
    } else {
      this.apiLoadBalancer.addListener("HttpListener", {
        port: 80,
        protocol: elbv2.ApplicationProtocol.HTTP,
        defaultTargetGroups: [apiTargetGroup],
      });
    }

    // Directly associate Regional WAFv2 WebACL with the API ALB (impossible with legacy App Runner)
    new wafv2.CfnWebACLAssociation(this, "ApiAlbWafAssociation", {
      resourceArn: this.apiLoadBalancer.loadBalancerArn,
      webAclArn: networkData.wafAcl.attrArn,
    });

    // 4. Deployable Python 3.12 Worker Lambdas (Packaged via apps/api/Dockerfile.lambda in immutable ECR)
    const commonWorkerEnv: Record<string, string> = {
      FROSTLINE_ENV: isProd ? "production" : "staging",
      FROSTLINE_RUNTIME_ROLE: "worker",
      FROSTLINE_SCHEDULER_MODE: "external",
      FROSTLINE_WEATHER_SCHEDULER_ENABLED: "false",
      FROSTLINE_EVENTBRIDGE_BUS_NAME: this.eventBus.eventBusName,
      FROSTLINE_DB_SECRET_ARN: networkData.dbSecret.secretArn,
      FROSTLINE_CLOUDWATCH_EMF_ENABLED: "true",
    };

    const workerVpcProps = {
      vpc: networkData.vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
      securityGroups: [workerSg],
      memorySize: 512,
      timeout: cdk.Duration.seconds(120),
      environment: commonWorkerEnv,
    };

    const workerDbSecretPolicy = new iam.PolicyStatement({
      sid: "WorkerDbSecretAndKmsRead",
      actions: ["secretsmanager:GetSecretValue", "kms:Decrypt"],
      resources: [networkData.dbSecret.secretArn, networkData.kmsKey.keyArn],
    });

    this.weatherWorkerFn = new lambda.DockerImageFunction(this, "WeatherSyncWorkerFn", {
      ...workerVpcProps,
      functionName: `frostline-weather-worker-${config.envName}`,
      code: lambda.DockerImageCode.fromEcr(importedWorkerRepo, {
        tagOrDigest: config.workerImageTag,
        cmd: ["frostline.weather.worker.lambda_handler"],
      }),
    });
    this.weatherWorkerFn.addToRolePolicy(workerDbSecretPolicy);

    this.outboxRelayFn = new lambda.DockerImageFunction(this, "OutboxRelayFn", {
      ...workerVpcProps,
      functionName: `frostline-outbox-relay-${config.envName}`,
      code: lambda.DockerImageCode.fromEcr(importedWorkerRepo, {
        tagOrDigest: config.workerImageTag,
        cmd: ["frostline.workers.outbox_relay.lambda_handler"],
      }),
    });
    this.outboxRelayFn.addToRolePolicy(workerDbSecretPolicy);
    this.eventBus.grantPutEventsTo(this.outboxRelayFn);

    this.eventProcessorFn = new lambda.DockerImageFunction(this, "EventProcessorFn", {
      ...workerVpcProps,
      functionName: `frostline-event-processor-${config.envName}`,
      code: lambda.DockerImageCode.fromEcr(importedWorkerRepo, {
        tagOrDigest: config.workerImageTag,
        cmd: ["frostline.workers.event_processor.lambda_handler"],
      }),
    });
    this.eventProcessorFn.addToRolePolicy(workerDbSecretPolicy);
    this.eventProcessorFn.addEventSource(
      new lambdaEventSources.SqsEventSource(this.riskReassessmentQueue, {
        batchSize: 10,
        reportBatchItemFailures: true,
      })
    );

    // 5. EventBridge Scheduler (Zero Duplicate Cron Across Horizontally Scaled API Instances)
    const schedulerRole = new iam.Role(this, "EventBridgeSchedulerRole", {
      assumedBy: new iam.ServicePrincipal("scheduler.amazonaws.com"),
    });
    this.weatherWorkerFn.grantInvoke(schedulerRole);
    this.outboxRelayFn.grantInvoke(schedulerRole);
    this.eventsDlq.grantSendMessages(schedulerRole);

    new scheduler.CfnSchedule(this, "WeatherIngestionSchedule", {
      name: `frostline-weather-sync-${config.envName}`,
      description: "Periodic Open-Meteo ingestion & stale-data detection across active districts",
      flexibleTimeWindow: { mode: "FLEXIBLE", maximumWindowInMinutes: 2 },
      scheduleExpression: "rate(30 minutes)",
      target: {
        arn: this.weatherWorkerFn.functionArn,
        roleArn: schedulerRole.roleArn,
        deadLetterConfig: { arn: this.eventsDlq.queueArn },
        retryPolicy: { maximumRetryAttempts: 2, maximumEventAgeInSeconds: 600 },
      },
    });

    new scheduler.CfnSchedule(this, "OutboxRelaySchedule", {
      name: `frostline-outbox-relay-${config.envName}`,
      description: "Drains PostgreSQL domain_outbox_events to Amazon EventBridge",
      flexibleTimeWindow: { mode: "OFF" },
      scheduleExpression: "rate(1 minute)",
      target: {
        arn: this.outboxRelayFn.functionArn,
        roleArn: schedulerRole.roleArn,
        deadLetterConfig: { arn: this.eventsDlq.queueArn },
        retryPolicy: { maximumRetryAttempts: 2, maximumEventAgeInSeconds: 120 },
      },
    });

    // 6. Step Functions Human-Governed Emergency Escalation Workflow (NEVER auto-dispatches)
    const notifyResponders = new sfnTasks.SnsPublish(this, "NotifyFieldResponders", {
      topic: this.districtAlertsTopic,
      subject: "FROSTLINE Critical Incident — Field Verification Required",
      message: sfn.TaskInput.fromJsonPathAt("$"),
      resultPath: "$.responderNotification",
    });

    const waitAckWindow = new sfn.Wait(this, "WaitHumanAckWindow", {
      time: sfn.WaitTime.duration(cdk.Duration.minutes(15)),
    });

    const notifyCommanderEscalation = new sfnTasks.SnsPublish(this, "EscalateToCommander", {
      topic: this.districtAlertsTopic,
      subject: "FROSTLINE SLA Escalation — Commander Human Approval Required",
      message: sfn.TaskInput.fromJsonPathAt("$"),
      resultPath: "$.commanderEscalation",
    });

    const awaitHumanCommandApproval = new sfn.Pass(this, "AwaitingHumanCommandApproval", {
      comment:
        "Safety invariant: AI and automated workflows never dispatch rescue units without human commander approval.",
      result: sfn.Result.fromObject({
        dispatchAuthorized: false,
        requiresHumanCommanderApproval: true,
      }),
      resultPath: "$.governance",
    });

    const workflowDef = notifyResponders
      .next(waitAckWindow)
      .next(notifyCommanderEscalation)
      .next(awaitHumanCommandApproval);

    this.emergencyEscalationWorkflow = new sfn.StateMachine(this, "EmergencyEscalationWorkflow", {
      stateMachineName: `frostline-emergency-escalation-${config.envName}`,
      definitionBody: sfn.DefinitionBody.fromChainable(workflowDef),
      timeout: cdk.Duration.hours(2),
      tracingEnabled: true,
    });

    // 7. EventBridge Rules Routing FROSTLINE Domain Events
    new events.Rule(this, "RiskReassessmentRule", {
      eventBus: this.eventBus,
      ruleName: `frostline-risk-reassessment-${config.envName}`,
      eventPattern: {
        source: ["frostline.platform"],
        detailType: [
          "frostline.v1.0.pass.status_changed",
          "frostline.v1.0.road.status_changed",
          "frostline.v1.0.weather.updated",
          "frostline.v1.0.resource.inventory_updated",
        ],
      },
      targets: [
        new targets.SqsQueue(this.riskReassessmentQueue, {
          deadLetterQueue: this.eventsDlq,
        }),
      ],
    });

    new events.Rule(this, "CriticalEmergencyEscalationRule", {
      eventBus: this.eventBus,
      ruleName: `frostline-critical-escalation-${config.envName}`,
      eventPattern: {
        source: ["frostline.platform"],
        detailType: [
          "frostline.v1.0.emergency.report_submitted",
          "frostline.v1.0.visual.incident_submitted",
        ],
        detail: {
          severity: ["critical"],
        },
      },
      targets: [
        new targets.SfnStateMachine(this.emergencyEscalationWorkflow, {
          deadLetterQueue: this.eventsDlq,
        }),
      ],
    });

    new cdk.CfnOutput(this, "ApiAlbDnsName", {
      value: this.apiLoadBalancer.loadBalancerDnsName,
    });
    new cdk.CfnOutput(this, "EcsClusterName", {
      value: this.ecsCluster.clusterName,
    });
    new cdk.CfnOutput(this, "EcsServiceName", {
      value: this.apiService.serviceName,
    });
    new cdk.CfnOutput(this, "EventBusName", {
      value: this.eventBus.eventBusName,
    });
  }
}
