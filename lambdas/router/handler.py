import json
import os
from typing import Any, Dict, List

import boto3

sns = boto3.client("sns")

TOPIC_ARN = os.environ["FANOUT_TOPIC_ARN"]

def _parse_record_value(record: Dict[str, Any]) -> Dict[str, Any]:
    # Supports either direct JSON (for tests/manual invokes) or MSK Lambda event format.
    if "value" in record:
        v = record["value"]
        if isinstance(v, (bytes, bytearray)):
            v = v.decode("utf-8")
        if isinstance(v, str):
            return json.loads(v)
        if isinstance(v, dict):
            return v
    # Fallback for direct invocation
    return record

def handler(event, context):
    published = 0
    errors: List[Dict[str, Any]] = []

    # MSK Lambda event typically has: event["records"][<topic-partition>] = [ { value: "base64?" }, ...]
    records_container = event.get("records")
    if isinstance(records_container, dict):
        record_batches = []
        for _, recs in records_container.items():
            record_batches.extend(recs or [])
    elif isinstance(records_container, list):
        record_batches = records_container
    else:
        record_batches = [event]

    for rec in record_batches:
        try:
            msg = _parse_record_value(rec)
            submission_id = msg.get("submission_id")
            challenge_id = msg.get("challenge_id")
            if not submission_id or not challenge_id:
                raise ValueError("missing required fields: submission_id, challenge_id")

            sns.publish(
                TopicArn=TOPIC_ARN,
                Message=json.dumps(msg),
                MessageAttributes={
                    "challenge_id": {"DataType": "String", "StringValue": str(challenge_id)}
                },
            )
            published += 1
        except Exception as e:
            errors.append({"error": str(e), "record": rec})

    # Router returns summary; failures rely on lambda async retry + DLQ if configured.
    return {"published": published, "errors": errors}
