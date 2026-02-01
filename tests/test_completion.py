import os
import boto3
from botocore.stub import Stubber

import lambdas.completion.handler as mod

def test_completion_ignores_non_stopped():
    out = mod.handler({"detail":{"lastStatus":"RUNNING"}}, None)
    assert out["ignored"] is True

def test_completion_calls_describe_tasks(monkeypatch):
    os.environ["SUBMISSION_API_BASE_URL"] = "https://api.example.com"
    os.environ["AUTH0_DOMAIN"] = "example.auth0.com"
    os.environ["AUTH0_CLIENT_ID"] = "cid"
    os.environ["AUTH0_CLIENT_SECRET"] = "csec"
    os.environ["AUTH0_AUDIENCE"] = "aud"

    monkeypatch.setattr(mod, "get_m2m_token", lambda: "tok")

    ecs = boto3.client("ecs", region_name="us-east-1")
    stub = Stubber(ecs)
    monkeypatch.setattr(mod, "ecs", ecs)

    cluster = "arn:cluster"
    task = "arn:task"
    stub.add_response("describe_tasks", {
        "tasks":[{
            "overrides":{
                "containerOverrides":[{"environment":[
                    {"name":"SUBMISSION_ID","value":"s1"},
                    {"name":"CHALLENGE_ID","value":"mm-a"},
                    {"name":"SCORER_TYPE","value":"accuracy"},
                ]}]
            }
        }]
    }, {"cluster": cluster, "tasks":[task], "include":["TAGS"]})

    class Resp:
        status_code = 200
        def raise_for_status(self): return None
    monkeypatch.setattr(mod.requests, "post", lambda *a, **k: Resp())

    with stub:
        out = mod.handler({
            "detail":{
                "lastStatus":"STOPPED",
                "clusterArn": cluster,
                "taskArn": task,
                "containers":[{"exitCode":0}],
            }
        }, None)
    assert out["updated"] is True
