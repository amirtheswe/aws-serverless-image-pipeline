# AWS Serverless Image Processing Pipeline

Event-driven serverless image processing pipeline built on AWS (`eu-north-1`). Uploaded images in a private S3 source bucket trigger SQS messages consumed by an AWS Lambda function (Python 3.12 + Pillow Layer) that validates, watermarks, compresses (<= 50 KB JPEG), generates a thumbnail, writes metadata to DynamoDB, publishes status alerts to SNS, and serves processed assets privately through CloudFront OAC.

## Solution Architecture

![Architecture Diagram](./architecture.png)

**Data Flow:**
`S3 Source Bucket (Private)` -> `SQS Queue (+ DLQ, maxReceiveCount=3)` -> `AWS Lambda (Python 3.12 + Pillow Layer)` -> `S3 Processed Bucket (Private)` + `DynamoDB (image-metadata)` + `SNS (image-pipeline-alerts)` -> `CloudFront CDN (OAC / HTTPS)`

## AWS Services Used

| Service | Role in Architecture | Key Configuration |
|---|---|---|
| **Amazon S3 (Source & Processed)** | Stores raw uploads and processed/thumbnail outputs | Block Public Access enabled; 7-day expiration lifecycle rule on source bucket |
| **Amazon SQS + DLQ** | Decouples uploads from compute and isolates failures | `VisibilityTimeout=180s` (6x Lambda timeout); Redrive Policy `maxReceiveCount=3` to DLQ |
| **AWS Lambda + Layer** | Validates, watermarks, compresses (<= 50 KB), and creates 256px thumbnails | Python 3.12, `256 MB` RAM, `30s` timeout, `manylinux2014_x86_64` Pillow layer, config via env vars |
| **Amazon DynamoDB** | Persists image processing metadata and size metrics | `PAY_PER_REQUEST` (On-Demand) billing, partition key `id` (String) |
| **Amazon SNS** | Publishes completion notifications | Topic `image-pipeline-alerts` |
| **Amazon CloudFront** | Global HTTPS delivery for processed assets | `PriceClass_100`, `CachingOptimized`, Origin Access Control (OAC) with SigV4 |
| **AWS IAM & CloudWatch** | Least-privilege access and execution logging | Scoped policies per bucket/queue/table/topic/log-group ARN |

## Security & Cost Controls

* **Private S3 with CloudFront OAC:** Processed S3 bucket blocks all public access; bucket policy allows `s3:GetObject` only for the specific CloudFront distribution ARN (`AWS:SourceArn`). Direct S3 URLs return `403 Forbidden`.
* **Confused-Deputy Protection:** SQS queue policy restricts `sqs:SendMessage` from `s3.amazonaws.com` using both `aws:SourceArn` and `aws:SourceAccount` conditions.
* **Least-Privilege Lambda Role:** `iam/lambda-policy.json` grants exact actions (`s3:GetObject` on source, `s3:PutObject` on processed, `sqs:ReceiveMessage`/`DeleteMessage`, `dynamodb:PutItem`, `sns:Publish`, CloudWatch Logs) with zero wildcard service permissions.
* **Zero Hardcoded Config:** Bucket, DynamoDB table, partition key, and SNS topic ARN are injected via Lambda environment variables.
* **Cost Optimization:** 100% serverless pay-per-use stack + 7-day S3 expiration rule on raw uploads (`iam/s3-lifecycle.json`) + CloudFront `PriceClass_100`.

## Live Demo & Verified Output

* **Live Processed Image (CloudFront HTTPS):** `https://d1zjowxr5wfwoh.cloudfront.net/resized/test-9b577cf1.jpg`
* **Observed End-to-End Test (`test.jpg`):**
  * Input size: `67,952 bytes` (800x600 JPEG)
  * Output resized + watermarked: `38,430 bytes` (`resized/test-9b577cf1.jpg`)
  * Output thumbnail (256px): `10,086 bytes` (`thumbnails/test-9b577cf1.jpg`)
  * DynamoDB `image-metadata`: recorded `status: PROCESSED`, dimensions, byte sizes, and UTC timestamp.

## Repository Structure

    .
    ├── architecture.png                   # Solution architecture diagram (draw.io)
    ├── iam/
    │   ├── lambda-policy.json             # Least-privilege Lambda execution policy (sanitized)
    │   ├── lambda-trust-policy.json       # Lambda service trust policy
    │   ├── s3-cloudfront-oac-policy.json  # Processed bucket OAC policy (sanitized)
    │   ├── s3-lifecycle.json              # 7-day raw upload expiration rule
    │   └── sqs-queue-policy.json          # S3-to-SQS queue policy (sanitized)
    ├── src/
    │   └── lambda_function.py             # Image validation, watermarking, resizing, metadata & alerts
    └── README.md

## Future Enhancements

* Add API Gateway + pre-signed URL generator endpoint for direct browser uploads.
* Orchestrate multi-stage pipelines (validate -> resize -> watermark -> metadata) using AWS Step Functions.
* Provision the entire stack declaratively with Terraform modules.
