import * as cdk from "aws-cdk-lib";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as ecr from "aws-cdk-lib/aws-ecr";
import * as iam from "aws-cdk-lib/aws-iam";
import * as kms from "aws-cdk-lib/aws-kms";
import * as rds from "aws-cdk-lib/aws-rds";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import { Construct } from "constructs";

import type { FrostlineEnvConfig } from "./config";

export interface FrostlineNetworkDataStackProps extends cdk.StackProps {
  config: FrostlineEnvConfig;
}

export class FrostlineNetworkDataStack extends cdk.Stack {
  public readonly vpc: ec2.Vpc;
  public readonly kmsKey: kms.Key;
  public readonly rdsSecurityGroup: ec2.SecurityGroup;
  public readonly albSecurityGroup: ec2.SecurityGroup;
  public readonly apiSecurityGroup: ec2.SecurityGroup;
  public readonly workerSecurityGroup: ec2.SecurityGroup;
  public readonly database: rds.DatabaseInstance;
  public readonly dbSecret: secretsmanager.ISecret;
  public readonly jwtSecret: secretsmanager.Secret;
  public readonly schedulerTokenSecret: secretsmanager.Secret;
  public readonly evidenceBucket: s3.Bucket;
  public readonly webBucket: s3.Bucket;
  public readonly webDistribution: cloudfront.Distribution;
  public readonly wafAcl: wafv2.CfnWebACL;
  public readonly apiRepository: ecr.Repository;
  public readonly workerRepository: ecr.Repository;

  constructor(scope: Construct, id: string, props: FrostlineNetworkDataStackProps) {
    super(scope, id, props);
    const { config } = props;
    const isProd = config.envName === "production";

    // 1. Customer Managed KMS Key with automatic annual rotation
    this.kmsKey = new kms.Key(this, "FrostlineCmk", {
      alias: `alias/frostline-${config.envName}-cmk`,
      description: `FROSTLINE (${config.envName}) CMK for RDS, S3 evidence, Secrets, SQS & SNS`,
      enableKeyRotation: true,
      removalPolicy: isProd ? cdk.RemovalPolicy.RETAIN : cdk.RemovalPolicy.DESTROY,
    });

    // 2. Private VPC in ap-south-1 (2 explicit AZs for deterministic offline/CI synthesis)
    this.vpc = new ec2.Vpc(this, "FrostlineVpc", {
      availabilityZones: [`${config.region}a`, `${config.region}b`],
      natGateways: config.natGateways,
      subnetConfiguration: [
        { name: "public", subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 },
        { name: "private-app", subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS, cidrMask: 24 },
        { name: "isolated-db", subnetType: ec2.SubnetType.PRIVATE_ISOLATED, cidrMask: 24 },
      ],
    });

    this.rdsSecurityGroup = new ec2.SecurityGroup(this, "RdsSecurityGroup", {
      vpc: this.vpc,
      description: "Authoritative RDS PostgreSQL 16 + PostGIS security group",
      allowAllOutbound: false,
    });
    this.albSecurityGroup = new ec2.SecurityGroup(this, "ApiAlbSg", {
      vpc: this.vpc,
      description: "Public Application Load Balancer security group (WAFv2 protected)",
      allowAllOutbound: false,
    });
    this.apiSecurityGroup = new ec2.SecurityGroup(this, "ApiEcsTaskSg", {
      vpc: this.vpc,
      description: "Private ECS Fargate API task security group",
      allowAllOutbound: true,
    });
    this.workerSecurityGroup = new ec2.SecurityGroup(this, "WorkerLambdaSg", {
      vpc: this.vpc,
      description: "Background weather and event-processor Lambda security group",
      allowAllOutbound: true,
    });

    this.albSecurityGroup.addIngressRule(
      ec2.Peer.anyIpv4(),
      ec2.Port.tcp(443),
      "Allow HTTPS traffic to WAF-protected API ALB"
    );
    this.albSecurityGroup.addIngressRule(
      ec2.Peer.anyIpv4(),
      ec2.Port.tcp(80),
      "Allow HTTP traffic to API ALB (redirected to HTTPS when ACM cert configured)"
    );
    this.albSecurityGroup.addEgressRule(
      this.apiSecurityGroup,
      ec2.Port.tcp(8000),
      "Forward validated requests to private ECS Fargate API tasks on port 8000"
    );
    this.apiSecurityGroup.addIngressRule(
      this.albSecurityGroup,
      ec2.Port.tcp(8000),
      "Accept API traffic strictly from the WAF-protected ALB"
    );
    this.rdsSecurityGroup.addIngressRule(
      this.apiSecurityGroup,
      ec2.Port.tcp(5432),
      "Allow PostgreSQL access only from private ECS Fargate API tasks"
    );
    this.rdsSecurityGroup.addIngressRule(
      this.workerSecurityGroup,
      ec2.Port.tcp(5432),
      "Allow PostgreSQL access only from FROSTLINE worker Lambdas"
    );

    // 3. Authoritative RDS PostgreSQL 16 (PostGIS enabled via Alembic migration 0001)
    this.database = new rds.DatabaseInstance(this, "FrostlinePostgres", {
      instanceIdentifier: `frostline-${config.envName}-pg`,
      engine: rds.DatabaseInstanceEngine.postgres({
        version: rds.PostgresEngineVersion.VER_16_4,
      }),
      instanceType: ec2.InstanceType.of(ec2.InstanceClass.T4G, ec2.InstanceSize.MEDIUM),
      vpc: this.vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
      securityGroups: [this.rdsSecurityGroup],
      publiclyAccessible: false,
      databaseName: "frostline",
      credentials: rds.Credentials.fromGeneratedSecret("frostline", {
        secretName: `frostline/${config.envName}/db-credentials`,
        encryptionKey: this.kmsKey,
      }),
      multiAz: config.rdsMultiAz,
      allocatedStorage: config.rdsAllocatedStorageGb,
      maxAllocatedStorage: config.rdsAllocatedStorageGb * 3,
      storageType: rds.StorageType.GP3,
      storageEncrypted: true,
      storageEncryptionKey: this.kmsKey,
      backupRetention: cdk.Duration.days(config.rdsBackupRetentionDays),
      deletionProtection: config.rdsDeletionProtection,
      autoMinorVersionUpgrade: true,
      removalPolicy: isProd ? cdk.RemovalPolicy.SNAPSHOT : cdk.RemovalPolicy.DESTROY,
    });
    this.dbSecret = this.database.secret!;

    // 4. Application Secrets (JWT signing secret & EventBridge Scheduler shared token)
    this.jwtSecret = new secretsmanager.Secret(this, "JwtSecret", {
      secretName: `frostline/${config.envName}/jwt-secret`,
      description: "FROSTLINE HS256 JWT signing key (64 random characters)",
      encryptionKey: this.kmsKey,
      generateSecretString: {
        passwordLength: 64,
        excludePunctuation: true,
      },
    });

    this.schedulerTokenSecret = new secretsmanager.Secret(this, "SchedulerTokenSecret", {
      secretName: `frostline/${config.envName}/scheduler-token`,
      description: "Shared token for authenticated scheduled weather sync endpoint",
      encryptionKey: this.kmsKey,
      generateSecretString: {
        passwordLength: 48,
        excludePunctuation: true,
      },
    });

    // 5. Private S3 Evidence Storage Bucket (SSE-KMS, Block Public Access, SSL-only, 90d lifecycle)
    this.evidenceBucket = new s3.Bucket(this, "EvidenceBucket", {
      bucketName: `frostline-evidence-${config.envName}-${cdk.Aws.ACCOUNT_ID}-${config.region}`,
      encryption: s3.BucketEncryption.KMS,
      encryptionKey: this.kmsKey,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      versioned: true,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      lifecycleRules: [
        {
          id: "expire-sanitized-evidence-after-retention",
          enabled: true,
          expiration: cdk.Duration.days(config.mediaRetentionDays),
          noncurrentVersionExpiration: cdk.Duration.days(30),
        },
      ],
      removalPolicy: isProd ? cdk.RemovalPolicy.RETAIN : cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: !isProd,
    });

    // 6. Private S3 Web PWA Bucket + CloudFront OAC + Response Security Headers
    this.webBucket = new s3.Bucket(this, "WebPwaBucket", {
      bucketName: `frostline-web-${config.envName}-${cdk.Aws.ACCOUNT_ID}-${config.region}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      removalPolicy: isProd ? cdk.RemovalPolicy.RETAIN : cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: !isProd,
    });

    const securityHeadersPolicy = new cloudfront.ResponseHeadersPolicy(
      this,
      "PwaSecurityHeadersPolicy",
      {
        responseHeadersPolicyName: `frostline-${config.envName}-security-headers`,
        securityHeadersBehavior: {
          strictTransportSecurity: {
            accessControlMaxAge: cdk.Duration.days(365),
            includeSubdomains: true,
            override: true,
          },
          contentTypeOptions: { override: true },
          frameOptions: {
            frameOption: cloudfront.HeadersFrameOption.DENY,
            override: true,
          },
          referrerPolicy: {
            referrerPolicy: cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN,
            override: true,
          },
        },
      }
    );

    this.webDistribution = new cloudfront.Distribution(this, "WebDistribution", {
      comment: `FROSTLINE (${config.envName}) Offline-First PWA`,
      defaultRootObject: "index.html",
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(this.webBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        responseHeadersPolicy: securityHeadersPolicy,
        compress: true,
      },
      errorResponses: [
        { httpStatus: 403, responseHttpStatus: 200, responsePagePath: "/index.html" },
        { httpStatus: 404, responseHttpStatus: 200, responsePagePath: "/index.html" },
      ],
    });

    // 7. Regional AWS WAFv2 WebACL (rate-based flood defense + AWS Managed Common & SQLi rules)
    this.wafAcl = new wafv2.CfnWebACL(this, "ApiWafAcl", {
      name: `frostline-${config.envName}-acl`,
      scope: "REGIONAL",
      defaultAction: { allow: {} },
      visibilityConfig: {
        cloudWatchMetricsEnabled: true,
        metricName: `frostline-${config.envName}-waf`,
        sampledRequestsEnabled: true,
      },
      rules: [
        {
          name: "RateLimitPerIp",
          priority: 1,
          action: { block: {} },
          statement: {
            rateBasedStatement: {
              limit: 1000,
              aggregateKeyType: "IP",
            },
          },
          visibilityConfig: {
            cloudWatchMetricsEnabled: true,
            metricName: `frostline-${config.envName}-waf-ratelimit`,
            sampledRequestsEnabled: true,
          },
        },
        {
          name: "AWSManagedRulesCommonRuleSet",
          priority: 2,
          overrideAction: { none: {} },
          statement: {
            managedRuleGroupStatement: {
              vendorName: "AWS",
              name: "AWSManagedRulesCommonRuleSet",
            },
          },
          visibilityConfig: {
            cloudWatchMetricsEnabled: true,
            metricName: `frostline-${config.envName}-waf-common`,
            sampledRequestsEnabled: true,
          },
        },
        {
          name: "AWSManagedRulesSQLiRuleSet",
          priority: 3,
          overrideAction: { none: {} },
          statement: {
            managedRuleGroupStatement: {
              vendorName: "AWS",
              name: "AWSManagedRulesSQLiRuleSet",
            },
          },
          visibilityConfig: {
            cloudWatchMetricsEnabled: true,
            metricName: `frostline-${config.envName}-waf-sqli`,
            sampledRequestsEnabled: true,
          },
        },
      ],
    });

    // 8. ECR Repositories with IMMUTABLE tags + automatic scan-on-push (API & Lambda Workers)
    this.apiRepository = new ecr.Repository(this, "ApiEcrRepo", {
      repositoryName: `frostline-api-${config.envName}`,
      imageTagMutability: ecr.TagMutability.IMMUTABLE,
      imageScanOnPush: true,
      encryption: ecr.RepositoryEncryption.KMS,
      encryptionKey: this.kmsKey,
      lifecycleRules: [{ maxImageCount: 20 }],
      removalPolicy: isProd ? cdk.RemovalPolicy.RETAIN : cdk.RemovalPolicy.DESTROY,
    });

    this.workerRepository = new ecr.Repository(this, "WorkerEcrRepo", {
      repositoryName: `frostline-workers-${config.envName}`,
      imageTagMutability: ecr.TagMutability.IMMUTABLE,
      imageScanOnPush: true,
      encryption: ecr.RepositoryEncryption.KMS,
      encryptionKey: this.kmsKey,
      lifecycleRules: [{ maxImageCount: 20 }],
      removalPolicy: isProd ? cdk.RemovalPolicy.RETAIN : cdk.RemovalPolicy.DESTROY,
    });
    this.workerRepository.addToResourcePolicy(
      new iam.PolicyStatement({
        sid: "AllowSameAccountLambdaPull",
        principals: [new iam.ServicePrincipal("lambda.amazonaws.com")],
        actions: ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"],
        conditions: {
          StringEquals: {
            "aws:SourceAccount": cdk.Aws.ACCOUNT_ID,
          },
        },
      })
    );

    new cdk.CfnOutput(this, "WebDistributionDomain", {
      value: this.webDistribution.distributionDomainName,
    });
    new cdk.CfnOutput(this, "EvidenceBucketName", {
      value: this.evidenceBucket.bucketName,
    });
    new cdk.CfnOutput(this, "EcrRepositoryUri", {
      value: this.apiRepository.repositoryUri,
    });
    new cdk.CfnOutput(this, "WorkerEcrRepositoryUri", {
      value: this.workerRepository.repositoryUri,
    });
  }
}
