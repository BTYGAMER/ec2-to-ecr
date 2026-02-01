import json
import os
import types

import boto3
from botocore.stub import Stubber

from lambdas.router.handler import handler

def test_router_publishes_to_sns(monkeypatch):
    os.environ["FANOUT_TOPIC_ARN"] = "arn:aws:sns:us-east-1:123456789012:fanout"
    client = boto3.client("sns", region_name="us-east-1")
    stub = Stubber(client)

    monkeypatch.setattr("lambdas.router.handler.sns", client)

    expected_params = {
        "TopicArn": os.environ["FANOUT_TOPIC_ARN"],
        "Message": json.dumps({"submission_id":"s1","challenge_id":"mm-a","payload":{"x":1}}),
        "MessageAttributes": {"challenge_id": {"DataType":"String","StringValue":"mm-a"}}
    }
    stub.add_response("publish", {"MessageId":"mid"}, expected_params)

    with stub:
        out = handler({"records":[{"value": json.dumps({"submission_id":"s1","challenge_id":"mm-a","payload":{"x":1}})}]}, None)
    assert out["published"] == 1
    assert out["errors"] == []

def test_router_rejects_missing_fields(monkeypatch):
    os.environ["FANOUT_TOPIC_ARN"] = "arn:aws:sns:us-east-1:123456789012:fanout"
    out = handler({"records":[{"value": json.dumps({"challenge_id":"mm-a"})}]}, None)
    assert out["published"] == 0
    assert len(out["errors"]) == 1
