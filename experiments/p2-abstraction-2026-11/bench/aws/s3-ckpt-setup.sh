#!/usr/bin/env bash
# O1: S3 checkpoints for Spot jobs. Run once in AWS CloudShell (us-east-2) as an administrator (root).
set -euo pipefail
REGION=us-east-2
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET=solvers-spot-ckpt-$ACCOUNT
ROLE=solvers-spot-ckpt
USER_NAME=solvers-spot
OBJECTS="[\"s3:GetObject\",\"s3:PutObject\",\"s3:DeleteObject\",\"s3:AbortMultipartUpload\"]"
BUCKET_RULES="{\"Effect\":\"Allow\",\"Action\":\"s3:ListBucket\",\"Resource\":\"arn:aws:s3:::$BUCKET\"},{\"Effect\":\"Allow\",\"Action\":$OBJECTS,\"Resource\":\"arn:aws:s3:::$BUCKET/*\"}"
# 1. Private bucket; objects expire after 14 days (checkpoints are only needed while a run is alive).
aws s3api create-bucket --bucket "$BUCKET" --region "$REGION" --create-bucket-configuration LocationConstraint="$REGION"
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration \
  '{"Rules":[{"ID":"expire-14d","Status":"Enabled","Filter":{},"Expiration":{"Days":14},"AbortIncompleteMultipartUpload":{"DaysAfterInitiation":1}}]}'
# 2. EC2 role and instance profile: read/write this bucket only.
aws iam create-role --role-name "$ROLE" --assume-role-policy-document \
  '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' > /dev/null
aws iam put-role-policy --role-name "$ROLE" --policy-name ckpt-bucket \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[$BUCKET_RULES]}"
aws iam create-instance-profile --instance-profile-name "$ROLE" > /dev/null
aws iam add-role-to-instance-profile --instance-profile-name "$ROLE" --role-name "$ROLE"
# 3. solvers-spot: pass only this role, only to EC2; read/write/clean the bucket from the local machine.
# A managed policy is required because adding an inline policy exceeded the user's 2,048-character inline quota.
aws iam create-policy --policy-name "$ROLE-user" --query Policy.Arn --output text --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"iam:PassRole\",\"Resource\":\"arn:aws:iam::$ACCOUNT:role/$ROLE\",\"Condition\":{\"StringEquals\":{\"iam:PassedToService\":\"ec2.amazonaws.com\"}}},$BUCKET_RULES]}"
aws iam attach-user-policy --user-name "$USER_NAME" --policy-arn "arn:aws:iam::$ACCOUNT:policy/$ROLE-user"
echo "OK bucket=$BUCKET role=$ROLE instance-profile=$ROLE"
