"""Idempotent cross-platform LocalStack bootstrapper for FROSTLINE (S3, KMS, EventBridge, SQS, DLQ).

Usage:
    cd apps/api && uv run python ../../scripts/bootstrap_localstack.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT_URL = os.environ.get("AWS_ENDPOINT_URL", "http://127.0.0.1:4566")
REGION = os.environ.get("AWS_REGION", "ap-south-1")
BUCKET = os.environ.get("FROSTLINE_MEDIA_S3_BUCKET", "frostline-evidence-local")
BUS_NAME = os.environ.get("FROSTLINE_EVENTBRIDGE_BUS_NAME", "frostline-events-local")
QUEUE_NAME = "frostline-events-queue"
DLQ_NAME = "frostline-events-dlq"
RULE_NAME = "frostline-platform-to-sqs"


def _client(service: str) -> Any:
    kwargs: dict[str, Any] = {
        "region_name": REGION,
        "endpoint_url": ENDPOINT_URL,
        "aws_access_key_id": os.environ.get("AWS_ACCESS_KEY_ID", "test"),
        "aws_secret_access_key": os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    }
    if service == "s3":
        kwargs["config"] = Config(s3={"addressing_style": "path"})
    return boto3.client(service, **kwargs)


def wait_for_localstack(timeout_s: int = 60) -> None:
    deadline = time.time() + timeout_s
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            _client("s3").list_buckets()
            return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(2)
    raise RuntimeError(f"LocalStack at {ENDPOINT_URL} did not become ready: {last_err}")


def bootstrap() -> dict[str, Any]:
    wait_for_localstack()

    s3 = _client("s3")
    kms = _client("kms")
    sqs = _client("sqs")
    events = _client("events")

    # 1. Private S3 bucket
    try:
        s3.head_bucket(Bucket=BUCKET)
    except ClientError:
        if REGION == "us-east-1":
            s3.create_bucket(Bucket=BUCKET)
        else:
            s3.create_bucket(
                Bucket=BUCKET,
                CreateBucketConfiguration={"LocationConstraint": REGION},
            )
    s3.put_public_access_block(
        Bucket=BUCKET,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )

    # 2. KMS key for S3 SSE-KMS evidence encryption
    aliases = kms.list_aliases().get("Aliases", [])
    existing_alias = next(
        (a for a in aliases if a.get("AliasName") == "alias/frostline-evidence-local"), None
    )
    if existing_alias and existing_alias.get("TargetKeyId"):
        kms_key_id = existing_alias["TargetKeyId"]
    else:
        key_resp = kms.create_key(Description="FROSTLINE LocalStack S3 evidence encryption key")
        kms_key_id = key_resp["KeyMetadata"]["KeyId"]
        kms.create_alias(AliasName="alias/frostline-evidence-local", TargetKeyId=kms_key_id)

    # 3. SQS Dead-Letter Queue + Main Queue with RedrivePolicy (maxReceiveCount=3)
    dlq_url = sqs.create_queue(QueueName=DLQ_NAME)["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]

    redrive = json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "3"})
    queue_url = sqs.create_queue(
        QueueName=QUEUE_NAME,
        Attributes={"RedrivePolicy": redrive, "VisibilityTimeout": "30"},
    )["QueueUrl"]
    queue_arn = sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]

    # 4. EventBridge Custom Bus + Rule routing frostline.platform events -> SQS Queue
    try:
        events.describe_event_bus(Name=BUS_NAME)
    except ClientError:
        events.create_event_bus(Name=BUS_NAME)

    events.put_rule(
        Name=RULE_NAME,
        EventBusName=BUS_NAME,
        EventPattern=json.dumps({"source": ["frostline.platform"]}),
        State="ENABLED",
        Description="Route FROSTLINE transactional outbox domain events to SQS worker queue",
    )
    events.put_targets(
        Rule=RULE_NAME,
        EventBusName=BUS_NAME,
        Targets=[{"Id": "frostline-sqs-target", "Arn": queue_arn}],
    )

    return {
        "endpoint_url": ENDPOINT_URL,
        "region": REGION,
        "s3_bucket": BUCKET,
        "kms_key_id": kms_key_id,
        "eventbridge_bus_name": BUS_NAME,
        "eventbridge_rule_name": RULE_NAME,
        "sqs_queue_url": queue_url,
        "sqs_queue_arn": queue_arn,
        "sqs_dlq_url": dlq_url,
        "sqs_dlq_arn": dlq_arn,
    }


if __name__ == "__main__":
    try:
        info = bootstrap()
        print(json.dumps(info, indent=2))
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
