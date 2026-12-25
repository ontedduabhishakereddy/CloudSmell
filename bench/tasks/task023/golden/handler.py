import boto3

IDS_PER_REQUEST = 100  # keep each DescribeInstances request to a modest size

ec2 = boto3.client("ec2")


def lambda_handler(event, context):
    ids = event["instance_ids"]
    states = {}
    # An empty InstanceIds list would describe every instance, so only call
    # with IDs. Each chunk is paginated in case the response is split.
    for start in range(0, len(ids), IDS_PER_REQUEST):
        pages = ec2.get_paginator("describe_instances").paginate(InstanceIds=ids[start:start + IDS_PER_REQUEST])
        for page in pages:
            for reservation in page["Reservations"]:
                for instance in reservation["Instances"]:
                    states[instance["InstanceId"]] = instance["State"]["Name"]
    return {"states": states}
