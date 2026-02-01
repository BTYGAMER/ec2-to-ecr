# Validation

This file documents how the solution was validated and how to reproduce tests.

## 1) Unit tests (offline)

Unit tests use `botocore.stub.Stubber` to verify the AWS SDK calls and payloads without hitting AWS.

- Router Lambda:
  - Validates it publishes to SNS with correct `challenge_id` message attribute
  - Rejects malformed records (missing fields, invalid JSON)

- Challenge Lambda:
  - Loads configs from SSM (cached in module globals)
  - Starts one ECS task per scorer (no waiting)
  - Uses concurrency to avoid sequential bottleneck within one batch

- Completion Lambda:
  - Parses ECS Task State Change event
  - Calls submission API update endpoint with `SUCCESS` or `FAILED`

Run:
```bash
pip install -r lambdas/requirements-dev.txt
pytest -q
```

## 2) Integration test plan (AWS)

> You should run this in a dev AWS account/region.

### Step A — Deploy stack
Deploy with CDK (see README).

### Step B — Seed SSM configs
```bash
python scripts/seed_ssm.py --challenge mm-a --region us-east-1
```

### Step C — Publish a synthetic submission message
Since MSK wiring is environment-specific, you can validate the fan-out by invoking Router Lambda directly:

```json
{
  "submission_id": "sub-123",
  "challenge_id": "mm-a",
  "payload": {"foo": "bar"}
}
```

Invoke with:
```bash
aws lambda invoke --function-name <RouterLambdaName> --payload file://event.json out.json
```

Verify:
- SNS topic receives the message
- Correct SQS queue receives it (filter policy)
- Challenge Lambda runs and calls `ecs:RunTask` (CloudWatch Logs)
- ECS tasks start in cluster (ECS console)

### Step D — Completion
Force the ECS task to exit with 0 or non-zero and confirm:
- EventBridge triggers Completion Lambda
- Completion Lambda updates Submission API

## 3) Retry + DLQ validation

- SQS DLQ:
  - Temporarily break Challenge Lambda permissions to call ECS
  - Re-drive messages and confirm after `maxReceiveCount` they land in DLQ

- EventBridge DLQ:
  - Temporarily break Completion Lambda (raise exception)
  - Confirm EventBridge DLQ receives failed invocations

## 4) Idempotency considerations

Recommended production safeguards (not fully enforced here because the submission API contract is unknown):
- Use a deterministic `scoring_job_id = submission_id + scorer_type` and store a write-once record in DynamoDB
- Or enforce idempotency in the Submission API update endpoint

## 5) Video walkthrough (requested by challenge)

This zip **does not include a recorded video**. To produce one quickly:
- Use a screen recorder (Loom/Teams/QuickTime)
- Walk through: CDK deploy → seed SSM → invoke Router Lambda → show SQS → show ECS tasks → show Completion Lambda logs
- Save as `docs/validation_video.mp4` and attach to your submission bundle.

A suggested script is in `docs/video_script.md`.
