import json
import os

import boto3
from botocore.stub import Stubber

import lambdas.challenge_handler.handler as mod

def test_challenge_handler_runs_tasks(monkeypatch):
    # Env
    os.environ["CHALLENGE_ID"] = "mm-a"
    os.environ["ECS_CLUSTER_ARN"] = "arn:aws:ecs:us-east-1:123:cluster/c"
    os.environ["ECS_TASK_DEF_ARN"] = "arn:aws:ecs:us-east-1:123:task-definition/td:1"
    os.environ["ECS_SUBNETS"] = "subnet-1,subnet-2"
    os.environ["ECS_SECURITY_GROUPS"] = "sg-1"
    os.environ["ECS_ASSIGN_PUBLIC_IP"] = "DISABLED"
    os.environ["SUBMISSION_API_BASE_URL"] = "https://api.example.com"
    os.environ["AUTH0_DOMAIN"] = "example.auth0.com"
    os.environ["AUTH0_CLIENT_ID"] = "cid"
    os.environ["AUTH0_CLIENT_SECRET"] = "csec"
    os.environ["AUTH0_AUDIENCE"] = "aud"

    # Stub SSM + Auth0 token
    monkeypatch.setattr(mod, "get_m2m_token", lambda: "tok")
    monkeypatch.setattr(mod, "get_ssm_json", lambda name, ttl_seconds=300: (
        {"scorers":[{"type":"accuracy"},{"type":"latency"}]} if "challenges" in name else {"command":["echo","hi"]}
    ))

    ecs = boto3.client("ecs", region_name="us-east-1")
    stub = Stubber(ecs)
    monkeypatch.setattr(mod, "ecs", ecs)

    # We expect 2 run_task calls
    for _ in range(2):
        stub.add_response("run_task", {"tasks":[{"taskArn":"arn:task"}], "failures":[]})

    with stub:
        out = mod.handler({"Records":[{"body": json.dumps({"submission_id":"s1","challenge_id":"mm-a"})}]}, None)
    assert out["started"] == 2
    assert out["errors"] == []
