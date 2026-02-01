# Validation Video Script (5–8 minutes)

1. Show repo structure and architecture diagram (README mermaid).
2. Show CDK parameters you will deploy with.
3. `cdk deploy` output in terminal.
4. Show created resources in AWS console:
   - SNS topic
   - SQS queues + DLQs
   - Challenge Lambda(s)
   - ECS cluster + task definition
   - EventBridge rule + target DLQ
5. Seed SSM configs using `scripts/seed_ssm.py` (or show existing params).
6. Invoke Router Lambda with a sample submission payload.
7. Confirm message lands in correct per-challenge SQS.
8. Show Challenge Lambda logs: config loaded at cold start, RunTask called for each scorer.
9. Show ECS tasks starting and then finishing.
10. Show EventBridge trigger and Completion Lambda logs updating submission status.
11. Wrap up: point to DLQs and retry settings.
