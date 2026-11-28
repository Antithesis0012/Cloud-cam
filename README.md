# Emergency Cloud Cam

A mobile app that records emergency video straight to the cloud. Video is recorded in 10-second chunks and each chunk is uploaded to S3 as soon as it is saved. The backend merges the chunks into one video, even if the recording was interrupted by bad internet or the phone dying.

- **App:** Flutter (`lib/`)
- **Backend:** AWS serverless, deployed with SAM to AWS Academy Learner Lab (`backend/`)
- **AWS services:** Cognito, API Gateway, Lambda, S3, DynamoDB, SQS, SNS, EventBridge, CloudWatch, CloudFormation

## Docs
- [Backend setup & checklist](docs/backend-setup.md): architecture, every resource, deploy, demo tests
  

## Quick start (Linux / WSL)
```bash
# 1. paste Learner Lab credentials into .aws/credentials (see docs)
cp backend/deploy.env.example backend/deploy.env   # set OPS_EMAIL
bash backend/scripts/deploy.sh                      # deploys backend, writes lib/config/aws_config.dart
bash backend/scripts/smoke_test.sh                  # live end-to-end check
flutter run
```
