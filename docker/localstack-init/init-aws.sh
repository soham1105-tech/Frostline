#!/usr/bin/env bash
set -euo pipefail

REGION="${AWS_DEFAULT_REGION:-ap-south-1}"
BUCKET="frostline-evidence-local"
BUS_NAME="frostline-events-local"
QUEUE_NAME="frostline-events-queue"
DLQ_NAME="frostline-events-dlq"

echo "[FROSTLINE LocalStack] Bootstrapping S3, KMS, EventBridge, SQS & DLQ in ${REGION}..."

awslocal --region "${REGION}" s3api create-bucket \
  --bucket "${BUCKET}" \
  --create-bucket-configuration LocationConstraint="${REGION}" || true

DLQ_URL=$(awslocal --region "${REGION}" sqs create-queue --queue-name "${DLQ_NAME}" --query QueueUrl --output text)
DLQ_ARN=$(awslocal --region "${REGION}" sqs get-queue-attributes --queue-url "${DLQ_URL}" --attribute-names QueueArn --query Attributes.QueueArn --output text)

QUEUE_URL=$(awslocal --region "${REGION}" sqs create-queue \
  --queue-name "${QUEUE_NAME}" \
  --attributes "{\"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"${DLQ_ARN}\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\",\"VisibilityTimeout\":\"30\"}" \
  --query QueueUrl --output text)
QUEUE_ARN=$(awslocal --region "${REGION}" sqs get-queue-attributes --queue-url "${QUEUE_URL}" --attribute-names QueueArn --query Attributes.QueueArn --output text)

awslocal --region "${REGION}" events create-event-bus --name "${BUS_NAME}" || true
awslocal --region "${REGION}" events put-rule \
  --event-bus-name "${BUS_NAME}" \
  --name "frostline-platform-to-sqs" \
  --event-pattern '{"source":["frostline.platform"]}' \
  --state ENABLED

awslocal --region "${REGION}" events put-targets \
  --event-bus-name "${BUS_NAME}" \
  --rule "frostline-platform-to-sqs" \
  --targets "Id=frostline-sqs-target,Arn=${QUEUE_ARN}"

echo "[FROSTLINE LocalStack] Ready: bucket=${BUCKET} bus=${BUS_NAME} queue=${QUEUE_URL}"
