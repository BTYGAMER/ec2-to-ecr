# On-demand Scoring Fan-out Workflow (AWS CDK)

This repository implements the enhanced scoring workflow described in the challenge:

**Before (sequential, single Lambda):**
`MSK → Single Lambda → [SSM + Auth0 + ECS] × N scorers → Complete`

**After (fan-out + async completion):**
`MSK → Router Lambda → SNS → SQS (per challenge) → Challenge Lambda → ECS RunTask (async)`
`ECS Task State Change → EventBridge → Completion Lambda → Update submission status`

The design removes the always-on EC2 scorer host and triggers scoring **on-demand** using **ECS/Fargate**.
Configuration is fetched once at **cold start** (and cached) in the per-challenge Lambda.

---
## Contents

- `cdk/` – AWS CDK (TypeScript) infrastructure
- `lambdas/` – Router / Challenge / Completion lambdas (Python 3.11)
- `docs/validation.md` – How this was tested + validation checklist
- `scripts/seed_ssm.py` – Helper to seed SSM parameters for local/dev validation
- `scorer-image/` – Example container skeleton (push to ECR separately)

---
## Architecture

```mermaid
flowchart LR
  MSK[(MSK / Kafka)] --> RL[Router Lambda]
  RL --> SNS[SNS Topic]
  SNS -->|filter: challenge_id=A| SQSA[SQS Queue A]
  SNS -->|filter: challenge_id=B| SQSB[SQS Queue B]
  SQSA --> CLA[Challenge Lambda A]
  SQSB --> CLB[Challenge Lambda B]
  CLA --> ECS[ECS RunTask (Fargate)]
  CLB --> ECS
  ECS --> EB[EventBridge: ECS Task State Change]
  EB --> CL[Completion Lambda]
  CL --> API[Submission API: update status]
```

---
## Prerequisites

- AWS account + permissions to create: IAM, Lambda, SNS, SQS, EventBridge, ECS/Fargate, ECR, SSM, VPC
- Node.js 18+ and npm
- AWS CDK v2
- Python 3.11 (for lambda code + optional local tests)

---
## Deployment

### 1) Install dependencies

```bash
cd cdk
npm install
```

### 2) Bootstrap CDK (once per account/region)

```bash
npx cdk bootstrap
```

### 3) Deploy

The stack is parameterized so you can wire it into your real environment.

**Required parameters:**
- `EcrImageUri` – ECR image URI for the scorer container (e.g., `123456789012.dkr.ecr.us-east-1.amazonaws.com/scorer:latest`)
- `SubmissionApiBaseUrl` – base URL for submission API (e.g., `https://api.example.com`)
- `Auth0Domain`, `Auth0ClientId`, `Auth0ClientSecret`, `Auth0Audience` – Auth0 M2M config
- `ChallengeIds` – comma-separated challenge IDs that should have dedicated SQS + Lambda (e.g., `mm-a,mm-b`)

```bash
npx cdk deploy \
  --parameters EcrImageUri="REPLACE_ME" \
  --parameters SubmissionApiBaseUrl="https://REPLACE_ME" \
  --parameters Auth0Domain="REPLACE_ME" \
  --parameters Auth0ClientId="REPLACE_ME" \
  --parameters Auth0ClientSecret="REPLACE_ME" \
  --parameters Auth0Audience="REPLACE_ME" \
  --parameters ChallengeIds="mm-a,mm-b"
```

> **MSK hookup:** This stack creates the Router Lambda but does **not** hard-wire an MSK Event Source Mapping
> because MSK cluster ARNs, topics, VPC/subnets/security groups differ per environment.
> See **“Connecting MSK”** below for the exact steps and example CDK snippet.

---
## Configuration (SSM Parameter Store)

The per-challenge Lambda loads its configuration at cold start from SSM.

### Parameter naming

- Challenge config:  
  `/scoring/challenges/{challenge_id}`

- Scorer configs:  
  `/scoring/scorers/{scorer_type}`

### Example challenge config

`/scoring/challenges/mm-a`:

```json
{
  "challenge_id": "mm-a",
  "scorers": [
    {"type": "accuracy", "timeout_seconds": 900},
    {"type": "latency", "timeout_seconds": 900}
  ],
  "task_cpu": 1024,
  "task_memory": 2048
}
```

### Example scorer config

`/scoring/scorers/accuracy`:

```json
{
  "type": "accuracy",
  "command": ["python", "-m", "scorer.main", "--mode", "accuracy"]
}
```

You can seed sample parameters with:

```bash
python scripts/seed_ssm.py --challenge mm-a --region us-east-1
```

---
## Connecting MSK (Kafka) to Router Lambda

**Option A (recommended):** create/update the Event Source Mapping in CDK in your environment-specific stack.
You need:
- MSK cluster ARN
- Topic(s)
- VPC + subnets + security group allowing Lambda → MSK

Example snippet (add to `cdk/lib/scoring-stack.ts`):

```ts
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
// ...
routerFn.addEventSource(new lambdaEventSources.ManagedKafkaEventSource({
  clusterArn: 'arn:aws:kafka:REGION:ACCT:cluster/NAME/UUID',
  topic: 'submission-events',
  startingPosition: lambda.StartingPosition.LATEST,
  batchSize: 100,
}));
```

**Option B:** use the AWS console / CLI to create the event source mapping.

---
## Runtime flow (what each component does)

### Router Lambda
- Validates the Kafka record payload
- Extracts `challenge_id`
- Publishes to SNS with message attribute `challenge_id`

### Challenge Lambda (one per challenge)
- Triggered by the challenge’s SQS queue
- Loads challenge config and scorer configs from SSM at cold start (cached)
- Fetches Auth0 token (cached)
- Runs **ECS RunTask** for each scorer **asynchronously**
- Returns immediately (no waiting for task completion)

### Completion Lambda
- Triggered by EventBridge on `ECS Task State Change`
- Reads task overrides/env to identify `submission_id` and `challenge_id`
- Calls submission API to update status (success/fail + logs pointers if desired)

---
## Retries + DLQs

- Router Lambda: async DLQ (SQS) configured
- Each SQS queue has its own DLQ
- EventBridge → Completion Lambda: DLQ for failed invocations
- Backoff + idempotency notes included in `docs/validation.md`

---
## Local tests (unit)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r lambdas/requirements-dev.txt
pytest -q
```

---
## Notes / assumptions

- The ECS task container is expected to call back to the Submission API or emit logs; this repo focuses on orchestration.
- The completion step updates status based on task exit code. If you already have a different status contract, adjust `lambdas/completion/handler.py`.

---
## License

MIT (for challenge submission convenience)
