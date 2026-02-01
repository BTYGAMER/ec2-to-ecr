import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Tuple

import boto3

from lambdas.shared.auth0 import get_m2m_token
from lambdas.shared.config_cache import get_ssm_json

ecs = boto3.client("ecs")

CHALLENGE_ID = os.environ["CHALLENGE_ID"]
CLUSTER_ARN = os.environ["ECS_CLUSTER_ARN"]
TASK_DEF_ARN = os.environ["ECS_TASK_DEF_ARN"]
SUBNETS = os.environ["ECS_SUBNETS"].split(",")
SECURITY_GROUPS = os.environ["ECS_SECURITY_GROUPS"].split(",")
ASSIGN_PUBLIC_IP = os.environ.get("ECS_ASSIGN_PUBLIC_IP", "DISABLED")

CHALLENGE_PARAM = f"/scoring/challenges/{CHALLENGE_ID}"
SCORER_PARAM_PREFIX = "/scoring/scorers/"

def _run_task_for_scorer(submission: Dict[str, Any], scorer: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    scorer_type = scorer["type"]
    scorer_cfg = get_ssm_json(f"{SCORER_PARAM_PREFIX}{scorer_type}", ttl_seconds=300)

    # Cached token (module global inside auth0.py)
    token = get_m2m_token()

    # Allow scorer config to specify command overrides (optional)
    command = scorer_cfg.get("command")

    env = [
        {"name": "SUBMISSION_ID", "value": str(submission["submission_id"])},
        {"name": "CHALLENGE_ID", "value": str(submission["challenge_id"])},
        {"name": "SCORER_TYPE", "value": str(scorer_type)},
        {"name": "SUBMISSION_API_BASE_URL", "value": os.environ["SUBMISSION_API_BASE_URL"]},
        {"name": "SUBMISSION_API_TOKEN", "value": token},
    ]

    overrides = {
        "containerOverrides": [{
            "name": "scorer",
            "environment": env,
        }]
    }
    if command:
        overrides["containerOverrides"][0]["command"] = command

    resp = ecs.run_task(
        cluster=CLUSTER_ARN,
        taskDefinition=TASK_DEF_ARN,
        launchType="FARGATE",
        networkConfiguration={
            "awsvpcConfiguration": {
                "subnets": SUBNETS,
                "securityGroups": SECURITY_GROUPS,
                "assignPublicIp": ASSIGN_PUBLIC_IP
            }
        },
        overrides=overrides,
        startedBy=f"submission-{submission['submission_id']}"
    )

    failures = resp.get("failures") or []
    if failures:
        raise RuntimeError(f"ECS run_task failures: {failures}")

    task_arn = (resp.get("tasks") or [{}])[0].get("taskArn", "unknown")
    return scorer_type, {"taskArn": task_arn}

def handler(event, context):
    # SQS event format: event["Records"] list, each has body
    records = event.get("Records", [])
    results: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    # Cold-start cached config
    challenge_cfg = get_ssm_json(CHALLENGE_PARAM, ttl_seconds=300)
    scorers = challenge_cfg.get("scorers", [])

    for r in records:
        try:
            body = r.get("body", "{}")
            submission = json.loads(body)
            if submission.get("challenge_id") != CHALLENGE_ID:
                # Should not happen due to SNS->SQS filter policy; treat as error.
                raise ValueError(f"challenge_id mismatch: expected {CHALLENGE_ID}")

            # Fan out ECS tasks for each scorer (parallel threads)
            futures = []
            with ThreadPoolExecutor(max_workers=min(16, max(1, len(scorers)))) as ex:
                for scorer in scorers:
                    futures.append(ex.submit(_run_task_for_scorer, submission, scorer))
                for f in as_completed(futures):
                    scorer_type, info = f.result()
                    results.append({
                        "submission_id": submission["submission_id"],
                        "challenge_id": CHALLENGE_ID,
                        "scorer_type": scorer_type,
                        "ecs": info
                    })

            # Optionally: immediately update submission as "SCORING_STARTED"
            # left out because submission API contract is unknown.
        except Exception as e:
            errors.append({"error": str(e), "record": r})

    # Return immediately; task completion handled by EventBridge+Completion lambda.
    return {"started": len(results), "results": results, "errors": errors}
