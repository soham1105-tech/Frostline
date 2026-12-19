#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";

import { getEnvironmentConfig, type EnvironmentName } from "../lib/config";
import { FrostlineComputeEventsStack } from "../lib/compute-events-stack";
import { FrostlineNetworkDataStack } from "../lib/network-data-stack";
import { FrostlineObservabilityCicdStack } from "../lib/observability-cicd-stack";

const app = new cdk.App();

const rawEnv = String(app.node.tryGetContext("environment") ?? "staging");
const envName: EnvironmentName = rawEnv === "production" ? "production" : "staging";
const imageTag = app.node.tryGetContext("imageTag") as string | undefined;
const workerImageTag = app.node.tryGetContext("workerImageTag") as string | undefined;
const acmCertificateArn = app.node.tryGetContext("acmCertificateArn") as string | undefined;

const config = getEnvironmentConfig(envName, {
  apiImageTag: imageTag,
  workerImageTag,
  acmCertificateArn,
});

const awsEnv: cdk.Environment = {
  ...(process.env.CDK_DEFAULT_ACCOUNT ? { account: process.env.CDK_DEFAULT_ACCOUNT } : {}),
  region: config.region,
};

const networkData = new FrostlineNetworkDataStack(app, `FrostlineNetworkData-${envName}`, {
  env: awsEnv,
  config,
});

const computeEvents = new FrostlineComputeEventsStack(app, `FrostlineComputeEvents-${envName}`, {
  env: awsEnv,
  config,
  networkData,
});

new FrostlineObservabilityCicdStack(
  app,
  `FrostlineObservabilityCicd-${envName}`,
  {
    env: awsEnv,
    config,
    networkData,
    computeEvents,
  }
);

cdk.Tags.of(app).add("Project", "FROSTLINE");
cdk.Tags.of(app).add("Environment", envName);
cdk.Tags.of(app).add("ManagedBy", "AWS-CDK");
