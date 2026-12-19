export type EnvironmentName = "staging" | "production";

export interface FrostlineEnvConfig {
  envName: EnvironmentName;
  region: "ap-south-1";
  githubRepo: string;
  apiImageTag: string;
  workerImageTag: string;
  acmCertificateArn?: string;
  bedrockModelId: string;
  natGateways: number;
  rdsMultiAz: boolean;
  rdsDeletionProtection: boolean;
  rdsBackupRetentionDays: number;
  rdsAllocatedStorageGb: number;
  mediaRetentionDays: number;
  corsOrigins: string;
}

export function getEnvironmentConfig(
  envName: EnvironmentName,
  overrides?: Partial<
    Pick<FrostlineEnvConfig, "apiImageTag" | "workerImageTag" | "acmCertificateArn" | "corsOrigins">
  >
): FrostlineEnvConfig {
  const isProd = envName === "production";
  const imageTag = overrides?.apiImageTag ?? "sha-placeholder";
  return {
    envName,
    region: "ap-south-1",
    githubRepo: "soham1105-tech/Frostline",
    apiImageTag: imageTag,
    workerImageTag: overrides?.workerImageTag ?? imageTag,
    acmCertificateArn: overrides?.acmCertificateArn,
    bedrockModelId: "anthropic.claude-3-5-sonnet-20241022-v2:0",
    natGateways: isProd ? 2 : 1,
    rdsMultiAz: isProd,
    rdsDeletionProtection: isProd,
    rdsBackupRetentionDays: isProd ? 14 : 7,
    rdsAllocatedStorageGb: isProd ? 50 : 20,
    mediaRetentionDays: 90,
    corsOrigins:
      overrides?.corsOrigins ??
      (isProd ? "https://app.frostline.in" : "https://staging.frostline.in"),
  };
}
