import json
import os
from typing import Any, Dict, Optional

import boto3
import requests

from lambdas.shared.auth0 import get_m2m_token

ecs = boto3.client("ecs")

def _extract_env_from_event(detail: Dict[str, Any]) -> Dict[str, str]:
    # ECS task state change detail includes overrides/containerOverrides with environment sometimes,
    # but not always. We defensively call DescribeTasks to read overrides.
    cluster_arn = detail["clusterArn"]
    task_arn = detail["taskArn"]
    resp = ecs.describe_tasks(cluster=cluster_arn, tasks=[task_arn], include=["TAGS"])
    tasks = resp.get("tasks") or []
    if not tasks:
        return {}
    task = tasks[0]
    # Try overrides first
    env = {}
    overrides = (task.get("overrides") or {}).get("containerOverrides") or []
    for c in overrides:
        for e in c.get("environment") or []:
            env[e["name"]] = e["value"]
    return env

def handler(event, context):
    # EventBridge ECS Task State Change
    detail = event.get("detail") or {}
    last_status = detail.get("lastStatus")
    desired_status = detail.get("desiredStatus")
    if last_status != "STOPPED":
        return {"ignored": True, "reason": f"lastStatus={last_status}"}

    env = _extract_env_from_event(detail)
    submission_id = env.get("SUBMISSION_ID")
    challenge_id = env.get("CHALLENGE_ID")
    scorer_type = env.get("SCORER_TYPE")

    # Determine success based on container exit code
    containers = detail.get("containers") or []
    exit_code = None
    for c in containers:
        if c.get("exitCode") is not None:
            exit_code = c.get("exitCode")
            break
    status = "SUCCESS" if exit_code == 0 else "FAILED"

    # Call Submission API (example endpoint; adjust to your contract)
    base = os.environ["SUBMISSION_API_BASE_URL"].rstrip("/")
    token = get_m2m_token()

    if not submission_id:
        return {"error": "Missing SUBMISSION_ID in task overrides", "detail": detail}

    url = f"{base}/submissions/{submission_id}/status"
    payload = {
        "submission_id": submission_id,
        "challenge_id": challenge_id,
        "scorer_type": scorer_type,
        "status": status,
        "ecs_task_arn": detail.get("taskArn"),
        "exit_code": exit_code,
        "stopped_reason": detail.get("stoppedReason"),
    }
    r = requests.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=10)
    r.raise_for_status()
    return {"updated": True, "payload": payload, "api_status": r.status_code}
