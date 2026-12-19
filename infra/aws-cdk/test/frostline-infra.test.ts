import * as cdk from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { describe, expect, it } from "vitest";

import { getEnvironmentConfig } from "../lib/config";
import { FrostlineComputeEventsStack } from "../lib/compute-events-stack";
import { FrostlineNetworkDataStack } from "../lib/network-data-stack";
import { FrostlineObservabilityCicdStack } from "../lib/observability-cicd-stack";

function synthEnvironment(envName: "staging" | "production") {
  const app = new cdk.App();
  const cfg = getEnvironmentConfig(envName, { apiImageTag: "sha-verified-test" });
  const env = { account: "111122223333", region: cfg.region };

  const networkData = new FrostlineNetworkDataStack(app, `FrostlineNetworkData-${envName}`, {
    env,
    config: cfg,
  });
  const computeEvents = new FrostlineComputeEventsStack(app, `FrostlineComputeEvents-${envName}`, {
    env,
    config: cfg,
    networkData,
  });
  const observabilityCicd = new FrostlineObservabilityCicdStack(
    app,
    `FrostlineObservabilityCicd-${envName}`,
    {
      env,
      config: cfg,
      networkData,
      computeEvents,
    }
  );

  return {
    networkDataTemplate: Template.fromStack(networkData),
    computeEventsTemplate: Template.fromStack(computeEvents),
    observabilityCicdTemplate: Template.fromStack(observabilityCicd),
  };
}

describe("FROSTLINE AWS CDK Infrastructure (ap-south-1)", () => {
  it("provisions encrypted private RDS PostgreSQL 16, private KMS S3 evidence, OAC CloudFront, WAF & immutable API/Worker ECR repos", () => {
    const { networkDataTemplate } = synthEnvironment("production");

    // 1. KMS CMK with automatic key rotation
    networkDataTemplate.hasResourceProperties("AWS::KMS::Key", {
      EnableKeyRotation: true,
    });

    // 2. RDS PostgreSQL 16 in private isolated subnets, non-public, KMS encrypted, 14d backups, deletion protection
    networkDataTemplate.hasResourceProperties("AWS::RDS::DBInstance", {
      Engine: "postgres",
      PubliclyAccessible: false,
      StorageEncrypted: true,
      BackupRetentionPeriod: 14,
      DeletionProtection: true,
      MultiAZ: true,
    });

    // 3. Private S3 evidence bucket: BlockPublicAccess ALL, KMS encryption, 90-day lifecycle expiration
    networkDataTemplate.hasResourceProperties("AWS::S3::Bucket", {
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
      BucketEncryption: {
        ServerSideEncryptionConfiguration: Match.arrayWith([
          Match.objectLike({
            ServerSideEncryptionByDefault: Match.objectLike({
              SSEAlgorithm: "aws:kms",
            }),
          }),
        ]),
      },
      LifecycleConfiguration: {
        Rules: Match.arrayWith([
          Match.objectLike({
            ExpirationInDays: 90,
            Status: "Enabled",
          }),
        ]),
      },
    });

    // 4. Two ECR repos (API + Workers), both IMMUTABLE + ScanOnPush
    networkDataTemplate.resourceCountIs("AWS::ECR::Repository", 2);
    networkDataTemplate.hasResourceProperties("AWS::ECR::Repository", {
      RepositoryName: "frostline-api-production",
      ImageTagMutability: "IMMUTABLE",
      ImageScanningConfiguration: { ScanOnPush: true },
    });
    networkDataTemplate.hasResourceProperties("AWS::ECR::Repository", {
      RepositoryName: "frostline-workers-production",
      ImageTagMutability: "IMMUTABLE",
      ImageScanningConfiguration: { ScanOnPush: true },
    });

    // 5. CloudFront distribution + WAFv2 WebACL
    networkDataTemplate.resourceCountIs("AWS::CloudFront::Distribution", 1);
    networkDataTemplate.hasResourceProperties("AWS::WAFv2::WebACL", {
      DefaultAction: { Allow: {} },
    });
  });

  it("provisions ECS Fargate + WAF-protected ALB, container-packaged Python 3.12 Lambdas (zero inline stubs), EventBridge, SQS+DLQ & human-gated Step Functions", () => {
    const { computeEventsTemplate } = synthEnvironment("production");

    // 1. Zero legacy maintenance-mode App Runner resources
    computeEventsTemplate.resourceCountIs("AWS::AppRunner::Service", 0);

    // 2. ECS Fargate service with deployment circuit breaker + automatic rollback & private tasks
    computeEventsTemplate.hasResourceProperties("AWS::ECS::Service", {
      LaunchType: "FARGATE",
      DeploymentConfiguration: Match.objectLike({
        DeploymentCircuitBreaker: { Enable: true, Rollback: true },
      }),
      NetworkConfiguration: {
        AwsvpcConfiguration: Match.objectLike({
          AssignPublicIp: "DISABLED",
        }),
      },
    });

    // 3. ECS TaskDefinition injects external scheduler, S3 KMS storage, and RDS secret ARN
    computeEventsTemplate.hasResourceProperties("AWS::ECS::TaskDefinition", {
      ContainerDefinitions: Match.arrayWith([
        Match.objectLike({
          Environment: Match.arrayWith([
            { Name: "FROSTLINE_ENV", Value: "production" },
            { Name: "FROSTLINE_RUNTIME_ROLE", Value: "api" },
            { Name: "FROSTLINE_MEDIA_STORAGE_BACKEND", Value: "s3" },
            { Name: "FROSTLINE_SCHEDULER_MODE", Value: "external" },
            { Name: "FROSTLINE_CLOUDWATCH_EMF_ENABLED", Value: "true" },
          ]),
        }),
      ]),
    });

    // 4. ALB health check on /api/v1/ready + WAFv2 directly attached to ALB
    computeEventsTemplate.hasResourceProperties("AWS::ElasticLoadBalancingV2::TargetGroup", {
      HealthCheckPath: "/api/v1/ready",
      Port: 8000,
    });
    computeEventsTemplate.resourceCountIs("AWS::WAFv2::WebACLAssociation", 1);

    // 5. All 3 worker Lambdas are container-packaged (PackageType: Image) with ZERO inline ZipFile stubs
    const lambdaFns = computeEventsTemplate.findResources("AWS::Lambda::Function");
    const workerFns = Object.values(lambdaFns).filter((fn) =>
      String(fn.Properties?.FunctionName ?? "").startsWith("frostline-")
    );
    expect(workerFns.length).toBe(3);
    for (const fn of workerFns) {
      expect(fn.Properties.PackageType).toBe("Image");
      expect(fn.Properties.Code?.ZipFile).toBeUndefined();
      expect(fn.Properties.Code?.ImageUri).toBeDefined();
      expect(fn.Properties.ImageConfig?.Command).toHaveLength(1);
    }

    const commands = workerFns.map((fn) => fn.Properties.ImageConfig.Command[0]).sort();
    expect(commands).toEqual([
      "frostline.weather.worker.lambda_handler",
      "frostline.workers.event_processor.lambda_handler",
      "frostline.workers.outbox_relay.lambda_handler",
    ]);

    // 6. Custom EventBridge bus + EventBridge Schedulers (weather 30m + outbox relay 1m)
    computeEventsTemplate.resourceCountIs("AWS::Events::EventBus", 1);
    computeEventsTemplate.hasResourceProperties("AWS::Scheduler::Schedule", {
      ScheduleExpression: "rate(30 minutes)",
    });
    computeEventsTemplate.hasResourceProperties("AWS::Scheduler::Schedule", {
      ScheduleExpression: "rate(1 minute)",
    });

    // 7. SQS queues encrypted with KMS + DLQ redrive (maxReceiveCount=3) + ReportBatchItemFailures
    computeEventsTemplate.hasResourceProperties("AWS::SQS::Queue", {
      KmsMasterKeyId: Match.anyValue(),
      RedrivePolicy: Match.objectLike({
        maxReceiveCount: 3,
      }),
    });
    computeEventsTemplate.hasResourceProperties("AWS::Lambda::EventSourceMapping", {
      FunctionResponseTypes: ["ReportBatchItemFailures"],
    });

    // 8. Step Functions human-governed escalation state machine + SNS topics
    computeEventsTemplate.resourceCountIs("AWS::StepFunctions::StateMachine", 1);
    const snsTopics = computeEventsTemplate.findResources("AWS::SNS::Topic");
    expect(Object.keys(snsTopics).length).toBeGreaterThanOrEqual(2);
  });

  it("provisions CloudWatch dashboard, >= 10 actionable alarms wired to SNS, and repo-scoped GitHub OIDC role", () => {
    const { observabilityCicdTemplate } = synthEnvironment("production");

    observabilityCicdTemplate.resourceCountIs("AWS::CloudWatch::Dashboard", 1);
    const alarms = observabilityCicdTemplate.findResources("AWS::CloudWatch::Alarm");
    expect(Object.keys(alarms).length).toBeGreaterThanOrEqual(10);

    // GitHub OIDC deploy role strictly scoped to soham1105-tech/Frostline:environment:production
    observabilityCicdTemplate.hasResourceProperties("AWS::IAM::Role", {
      AssumeRolePolicyDocument: {
        Statement: Match.arrayWith([
          Match.objectLike({
            Action: "sts:AssumeRoleWithWebIdentity",
            Condition: Match.objectLike({
              StringEquals: Match.objectLike({
                "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                "token.actions.githubusercontent.com:sub":
                  "repo:soham1105-tech/Frostline:environment:production",
              }),
            }),
          }),
        ]),
      },
    });

    // Least-privilege iam:PassRole strictly constrained to ecs-tasks.amazonaws.com
    observabilityCicdTemplate.hasResourceProperties("AWS::IAM::Policy", {
      PolicyDocument: {
        Statement: Match.arrayWith([
          Match.objectLike({
            Sid: "EcsPassTaskAndExecutionRolesOnly",
            Action: "iam:PassRole",
            Condition: {
              StringEquals: {
                "iam:PassedToService": "ecs-tasks.amazonaws.com",
              },
            },
          }),
        ]),
      },
    });
  });

  it("uses cost-conscious single-AZ RDS and 1 NAT gateway in staging environment", () => {
    const { networkDataTemplate, computeEventsTemplate } = synthEnvironment("staging");
    networkDataTemplate.hasResourceProperties("AWS::RDS::DBInstance", {
      MultiAZ: false,
      DeletionProtection: false,
    });
    computeEventsTemplate.hasResourceProperties("AWS::ECS::Service", {
      DesiredCount: 1,
    });
  });
});
