import boto3


def lambda_handler(event, context):
    ec2 = boto3.client("ec2")  # smell: CS-004
    states = {}
    for instance_id in event["instance_ids"]:
        resp = ec2.describe_instances(InstanceIds=[instance_id])  # smell: CS-001, CS-003
        states[instance_id] = resp["Reservations"][0]["Instances"][0]["State"]["Name"]
    return {"states": states}
