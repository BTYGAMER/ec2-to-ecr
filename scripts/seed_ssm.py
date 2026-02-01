import argparse
import json
import boto3

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--challenge", required=True, help="challenge id e.g. mm-a")
    p.add_argument("--region", default=None)
    args = p.parse_args()

    ssm = boto3.client("ssm", region_name=args.region)

    challenge = {
        "challenge_id": args.challenge,
        "scorers": [
            {"type":"accuracy", "timeout_seconds": 900},
            {"type":"latency", "timeout_seconds": 900}
        ],
        "task_cpu": 1024,
        "task_memory": 2048
    }

    scorer_accuracy = {"type":"accuracy", "command":["python","-m","scorer.main","--mode","accuracy"]}
    scorer_latency = {"type":"latency", "command":["python","-m","scorer.main","--mode","latency"]}

    ssm.put_parameter(
        Name=f"/scoring/challenges/{args.challenge}",
        Value=json.dumps(challenge),
        Type="SecureString",
        Overwrite=True
    )
    ssm.put_parameter(
        Name="/scoring/scorers/accuracy",
        Value=json.dumps(scorer_accuracy),
        Type="SecureString",
        Overwrite=True
    )
    ssm.put_parameter(
        Name="/scoring/scorers/latency",
        Value=json.dumps(scorer_latency),
        Type="SecureString",
        Overwrite=True
    )
    print("Seeded SSM parameters.")

if __name__ == "__main__":
    main()
