#!/usr/bin/env bash
# Idempotent setup for Amazon Cognito User Pool (email 6-digit OTP verification) in ap-south-1.
# Run in AWS CloudShell. Keeps existing @frostline.in demo accounts untouched!
set -euo pipefail

REGION="ap-south-1"
ACCT="136467752701"
POOL_NAME="frostline-users-prod"
CLIENT_NAME="frostline-web-client"
ROLE_NAME="FrostlineEc2RuntimeRole"

echo "=== 1. Create or reuse Amazon Cognito User Pool ==="
POOL_ID=$(aws cognito-idp list-user-pools --region "$REGION" --max-results 50 \
  --query "UserPools[?Name=='${POOL_NAME}'].Id | [0]" --output text)
if [ -z "$POOL_ID" ] || [ "$POOL_ID" = "None" ]; then
  POOL_ID=$(aws cognito-idp create-user-pool \
    --region "$REGION" \
    --pool-name "$POOL_NAME" \
    --username-attributes email \
    --auto-verified-attributes email \
    --policies '{"PasswordPolicy":{"MinimumLength":10,"RequireUppercase":false,"RequireLowercase":true,"RequireNumbers":false,"RequireSymbols":false}}' \
    --verification-message-template '{"DefaultEmailOption":"CONFIRM_WITH_CODE","EmailSubject":"FROSTLINE verification code","EmailMessage":"Your FROSTLINE verification code is {####}"}' \
    --query 'UserPool.Id' --output text)
fi
echo "COGNITO_USER_POOL_ID=$POOL_ID"

echo "=== 2. Create or reuse public App Client (no secret, USER_PASSWORD_AUTH) ==="
CLIENT_ID=$(aws cognito-idp list-user-pool-clients --region "$REGION" --user-pool-id "$POOL_ID" \
  --max-results 50 --query "UserPoolClients[?ClientName=='${CLIENT_NAME}'].ClientId | [0]" --output text)
if [ -z "$CLIENT_ID" ] || [ "$CLIENT_ID" = "None" ]; then
  CLIENT_ID=$(aws cognito-idp create-user-pool-client \
    --region "$REGION" \
    --user-pool-id "$POOL_ID" \
    --client-name "$CLIENT_NAME" \
    --no-generate-secret \
    --explicit-auth-flows ALLOW_USER_PASSWORD_AUTH ALLOW_REFRESH_TOKEN_AUTH \
    --query 'UserPoolClient.ClientId' --output text)
fi
echo "COGNITO_CLIENT_ID=$CLIENT_ID"

echo "=== 3. Scope least-privilege Cognito permission to EC2 IAM role ==="
cat <<JSON > cognito_policy.json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "FrostlineCognitoEmailAuth",
      "Effect": "Allow",
      "Action": [
        "cognito-idp:SignUp",
        "cognito-idp:ConfirmSignUp",
        "cognito-idp:ResendConfirmationCode",
        "cognito-idp:InitiateAuth"
      ],
      "Resource": "arn:aws:cognito-idp:${REGION}:${ACCT}:userpool/${POOL_ID}"
    }
  ]
}
JSON
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name "FrostlineCognitoEmailAuth" \
  --policy-document file://cognito_policy.json

echo "=== DONE ==="
echo "COGNITO_USER_POOL_ID=$POOL_ID"
echo "COGNITO_CLIENT_ID=$CLIENT_ID"
