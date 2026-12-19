import * as cdk from "aws-cdk-lib";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as cwActions from "aws-cdk-lib/aws-cloudwatch-actions";
import * as iam from "aws-cdk-lib/aws-iam";
import { Construct } from "constructs";

import type { FrostlineComputeEventsStack } from "./compute-events-stack";
import type { FrostlineEnvConfig } from "./config";
import type { FrostlineNetworkDataStack } from "./network-data-stack";

export interface FrostlineObservabilityCicdStackProps extends cdk.StackProps {
  config: FrostlineEnvConfig;
  networkData: FrostlineNetworkDataStack;
  computeEvents: FrostlineComputeEventsStack;
}

export class FrostlineObservabilityCicdStack extends cdk.Stack {
  public readonly dashboard: cloudwatch.Dashboard;
  public readonly githubDeployRole: iam.Role;

  constructor(scope: Construct, id: string, props: FrostlineObservabilityCicdStackProps) {
    super(scope, id, props);
    const { config, networkData, computeEvents } = props;
    const snsAlarmAction = new cwActions.SnsAction(computeEvents.sreAlarmsTopic);

    // 1. Live Resource-Bound Metrics
    const api5xxMetric = new cloudwatch.Metric({
      namespace: "FROSTLINE/API",
      metricName: "ServerErrors",
      dimensionsMap: { Environment: config.envName },
      statistic: "Sum",
      period: cdk.Duration.minutes(5),
    });

    const apiLatencyP95Metric = new cloudwatch.Metric({
      namespace: "FROSTLINE/API",
      metricName: "LatencyMs",
      dimensionsMap: { Environment: config.envName },
      statistic: "p95",
      period: cdk.Duration.minutes(5),
    });

    const eventsDlqMetric = computeEvents.eventsDlq.metricApproximateNumberOfMessagesVisible({
      statistic: "Maximum",
      period: cdk.Duration.minutes(1),
    });

    const riskDlqMetric =
      computeEvents.riskReassessmentDlq.metricApproximateNumberOfMessagesVisible({
        statistic: "Maximum",
        period: cdk.Duration.minutes(1),
      });

    const rdsConnectionsMetric = networkData.database.metricDatabaseConnections({
      statistic: "Maximum",
      period: cdk.Duration.minutes(5),
    });

    const rdsFreeStorageMetric = networkData.database.metricFreeStorageSpace({
      statistic: "Minimum",
      period: cdk.Duration.minutes(5),
    });

    const weatherWorkerErrors = computeEvents.weatherWorkerFn.metricErrors({
      statistic: "Sum",
      period: cdk.Duration.minutes(30),
    });

    const eventProcessorErrors = computeEvents.eventProcessorFn.metricErrors({
      statistic: "Sum",
      period: cdk.Duration.minutes(5),
    });

    const ecsCpuMetric = computeEvents.apiService.metricCpuUtilization({
      statistic: "Average",
      period: cdk.Duration.minutes(5),
    });

    const alb5xxMetric = computeEvents.apiLoadBalancer.metrics.httpCodeElb(
      cdk.aws_elasticloadbalancingv2.HttpCodeElb.ELB_5XX_COUNT,
      {
        statistic: "Sum",
        period: cdk.Duration.minutes(5),
      }
    );

    // 2. Actionable CloudWatch Alarms Wired to SRE SNS Topic
    const alarms: cloudwatch.Alarm[] = [
      new cloudwatch.Alarm(this, "Api5xxHighAlarm", {
        alarmName: `frostline-api-5xx-high-${config.envName}`,
        alarmDescription: "API returned >= 5 server errors in 5 minutes.",
        metric: api5xxMetric,
        threshold: 5,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "ApiLatencyP95HighAlarm", {
        alarmName: `frostline-api-p95-latency-high-${config.envName}`,
        alarmDescription: "API p95 latency exceeded 1500 ms across 2 windows.",
        metric: apiLatencyP95Metric,
        threshold: 1500,
        evaluationPeriods: 2,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "OutboxEventsDlqAlarm", {
        alarmName: `frostline-outbox-dlq-nonzero-${config.envName}`,
        alarmDescription: "Domain events landed in EventBridge/SQS DLQ.",
        metric: eventsDlqMetric,
        threshold: 1,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "RiskReassessmentDlqAlarm", {
        alarmName: `frostline-risk-dlq-nonzero-${config.envName}`,
        alarmDescription: "Risk reassessment messages landed in DLQ.",
        metric: riskDlqMetric,
        threshold: 1,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "RdsConnectionsHighAlarm", {
        alarmName: `frostline-rds-connections-high-${config.envName}`,
        alarmDescription: "RDS PostgreSQL connections exceeded 80.",
        metric: rdsConnectionsMetric,
        threshold: 80,
        evaluationPeriods: 2,
        treatMissingData: cloudwatch.TreatMissingData.MISSING,
      }),
      new cloudwatch.Alarm(this, "RdsFreeStorageLowAlarm", {
        alarmName: `frostline-rds-free-storage-low-${config.envName}`,
        alarmDescription: "RDS free storage fell below 5 GB.",
        metric: rdsFreeStorageMetric,
        threshold: 5 * 1024 * 1024 * 1024,
        comparisonOperator: cloudwatch.ComparisonOperator.LESS_THAN_THRESHOLD,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.MISSING,
      }),
      new cloudwatch.Alarm(this, "WeatherWorkerErrorsAlarm", {
        alarmName: `frostline-weather-worker-errors-${config.envName}`,
        alarmDescription: "Scheduled weather ingestion Lambda errored.",
        metric: weatherWorkerErrors,
        threshold: 1,
        evaluationPeriods: 2,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "EventProcessorErrorsAlarm", {
        alarmName: `frostline-event-processor-errors-${config.envName}`,
        alarmDescription: "SQS event processor Lambda errored.",
        metric: eventProcessorErrors,
        threshold: 1,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "EcsCpuHighAlarm", {
        alarmName: `frostline-ecs-cpu-high-${config.envName}`,
        alarmDescription: "ECS Fargate API CPU utilization exceeded 85% across 2 windows.",
        metric: ecsCpuMetric,
        threshold: 85,
        evaluationPeriods: 2,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
      new cloudwatch.Alarm(this, "Alb5xxHighAlarm", {
        alarmName: `frostline-alb-5xx-high-${config.envName}`,
        alarmDescription: "API Application Load Balancer returned >= 5 ELB 5xx errors in 5m.",
        metric: alb5xxMetric,
        threshold: 5,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
    ];

    for (const alarm of alarms) {
      alarm.addAlarmAction(snsAlarmAction);
    }

    // 3. Centralized CloudWatch Operational Dashboard
    this.dashboard = new cloudwatch.Dashboard(this, "OperationsDashboard", {
      dashboardName: `FROSTLINE-Operations-${config.envName}-${config.region}`,
    });
    this.dashboard.addWidgets(
      new cloudwatch.GraphWidget({
        title: "API 5xx Errors & Latency (p95 ms)",
        width: 12,
        left: [api5xxMetric],
        right: [apiLatencyP95Metric],
      }),
      new cloudwatch.GraphWidget({
        title: "Event DLQ Depth & Lambda Worker Errors",
        width: 12,
        left: [eventsDlqMetric, riskDlqMetric],
        right: [weatherWorkerErrors, eventProcessorErrors],
      }),
      new cloudwatch.GraphWidget({
        title: "RDS PostgreSQL + PostGIS Connections & Free Storage",
        width: 12,
        left: [rdsConnectionsMetric],
        right: [rdsFreeStorageMetric],
      }),
      new cloudwatch.GraphWidget({
        title: "Step Functions Emergency Escalation Executions",
        width: 12,
        left: [
          computeEvents.emergencyEscalationWorkflow.metricStarted(),
          computeEvents.emergencyEscalationWorkflow.metricFailed(),
        ],
      })
    );

    // 4. GitHub Actions OIDC Provider + Environment-Scoped Least-Privilege Deploy Role
    const githubOidcProvider = new iam.OpenIdConnectProvider(this, "GitHubOidcProvider", {
      url: "https://token.actions.githubusercontent.com",
      clientIds: ["sts.amazonaws.com"],
    });

    this.githubDeployRole = new iam.Role(this, "GitHubActionsDeployRole", {
      roleName: `frostline-github-deploy-${config.envName}`,
      assumedBy: new iam.FederatedPrincipal(
        githubOidcProvider.openIdConnectProviderArn,
        {
          StringEquals: {
            "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
            "token.actions.githubusercontent.com:sub": `repo:${config.githubRepo}:environment:${config.envName}`,
          },
        },
        "sts:AssumeRoleWithWebIdentity"
      ),
      maxSessionDuration: cdk.Duration.hours(1),
    });

    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "EcrAuthToken",
        actions: ["ecr:GetAuthorizationToken"],
        resources: ["*"],
      })
    );
    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "EcrPushApiAndWorkerImages",
        actions: [
          "ecr:BatchCheckLayerAvailability",
          "ecr:CompleteLayerUpload",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
        ],
        resources: [
          networkData.apiRepository.repositoryArn,
          networkData.workerRepository.repositoryArn,
        ],
      })
    );
    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "WebBucketSync",
        actions: ["s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
        resources: [
          networkData.webBucket.bucketArn,
          `${networkData.webBucket.bucketArn}/*`,
        ],
      })
    );
    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "EcsDeployAndRollback",
        actions: [
          "ecs:DescribeServices",
          "ecs:UpdateService",
          "ecs:DescribeTaskDefinition",
          "ecs:RegisterTaskDefinition",
        ],
        resources: [
          computeEvents.apiService.serviceArn,
          `arn:aws:ecs:${config.region}:${cdk.Aws.ACCOUNT_ID}:task-definition/frostline-api-${config.envName}:*`,
          `arn:aws:ecs:${config.region}:${cdk.Aws.ACCOUNT_ID}:task-definition/frostline-api-${config.envName}`,
        ],
      })
    );
    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "EcsPassTaskAndExecutionRolesOnly",
        actions: ["iam:PassRole"],
        resources: [
          computeEvents.apiExecutionRole.roleArn,
          computeEvents.apiTaskRole.roleArn,
        ],
        conditions: {
          StringEquals: {
            "iam:PassedToService": "ecs-tasks.amazonaws.com",
          },
        },
      })
    );
    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "LambdaWorkerImageUpdateAndRollback",
        actions: [
          "lambda:UpdateFunctionCode",
          "lambda:GetFunction",
          "lambda:GetFunctionConfiguration",
        ],
        resources: [
          computeEvents.weatherWorkerFn.functionArn,
          computeEvents.outboxRelayFn.functionArn,
          computeEvents.eventProcessorFn.functionArn,
        ],
      })
    );
    this.githubDeployRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "CloudFrontInvalidation",
        actions: ["cloudfront:CreateInvalidation"],
        resources: [
          `arn:aws:cloudfront::${cdk.Aws.ACCOUNT_ID}:distribution/${networkData.webDistribution.distributionId}`,
        ],
      })
    );

    new cdk.CfnOutput(this, "GitHubDeployRoleArn", {
      value: this.githubDeployRole.roleArn,
    });
  }
}
