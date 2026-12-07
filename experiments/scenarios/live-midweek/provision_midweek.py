"""Create a temporary Proxy, or render its plan without creating resources."""

import argparse
import json

from checks import require
from runtime_config import OUT, env, plan, session

account = plan["account"]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--plan-only", action="store_true")
args = parser.parse_args()
rds = session.client("rds")
cluster = rds.describe_db_clusters(
    DBClusterIdentifier=env["AURORA_CLUSTER_ARN"].split(":cluster:")[-1]
)["DBClusters"][0]
subnet = rds.describe_db_subnet_groups(DBSubnetGroupName=cluster["DBSubnetGroup"])[
    "DBSubnetGroups"
][0]
runner_id = plan["runner_id"]
runner = session.client("ec2").describe_instances(InstanceIds=[runner_id])["Reservations"][0][
    "Instances"
][0]
require(runner["VpcId"] == subnet["VpcId"], "Required experiment condition was not met")
require(
    {t["Key"]: t["Value"] for t in runner["Tags"]}["Role"] == "scenario-runner",
    "Required experiment condition was not met",
)
proxy_name = plan["proxy_name"]
stack_name = plan["stack_name"]
secret = session.client("secretsmanager").describe_secret(SecretId=env["AURORA_SECRET_ARN"])
secret_statements = [
    {
        "Effect": "Allow",
        "Action": ["secretsmanager:GetSecretValue"],
        "Resource": secret["ARN"],
    }
]
if secret.get("KmsKeyId"):
    kms = session.client("kms").describe_key(KeyId=secret["KmsKeyId"])["KeyMetadata"]
    secret_statements.append(
        {
            "Effect": "Allow",
            "Action": ["kms:Decrypt"],
            "Resource": kms["Arn"],
            "Condition": {
                "StringEquals": {
                    "kms:ViaService": f"secretsmanager.{env['AWS_REGION']}.amazonaws.com"
                }
            },
        }
    )
template = {
    "AWSTemplateFormatVersion": "2010-09-09",
    "Description": "Temporary DAT432 Proxy calibration. Existing cluster parameters are unchanged.",
    "Resources": {
        "ProxyRole": {
            "Type": "AWS::IAM::Role",
            "Properties": {
                "AssumeRolePolicyDocument": {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Effect": "Allow",
                            "Principal": {"Service": "rds.amazonaws.com"},
                            "Action": "sts:AssumeRole",
                        }
                    ],
                },
                "Policies": [
                    {
                        "PolicyName": "ReadOneDatabaseSecret",
                        "PolicyDocument": {"Version": "2012-10-17", "Statement": secret_statements},
                    }
                ],
            },
        },
        "ProxySecurityGroup": {
            "Type": "AWS::EC2::SecurityGroup",
            "Properties": {
                "GroupDescription": "DAT432 temporary Proxy accepts only the workshop runner",
                "VpcId": subnet["VpcId"],
                "SecurityGroupIngress": [
                    {
                        "IpProtocol": "tcp",
                        "FromPort": 5432,
                        "ToPort": 5432,
                        "SourceSecurityGroupId": runner["SecurityGroups"][0]["GroupId"],
                    }
                ],
                "SecurityGroupEgress": [
                    {
                        "IpProtocol": "tcp",
                        "FromPort": 5432,
                        "ToPort": 5432,
                        "DestinationSecurityGroupId": cluster["VpcSecurityGroups"][0][
                            "VpcSecurityGroupId"
                        ],
                    }
                ],
            },
        },
        "DatabaseIngress": {
            "Type": "AWS::EC2::SecurityGroupIngress",
            "Properties": {
                "GroupId": cluster["VpcSecurityGroups"][0]["VpcSecurityGroupId"],
                "SourceSecurityGroupId": {"Ref": "ProxySecurityGroup"},
                "IpProtocol": "tcp",
                "FromPort": 5432,
                "ToPort": 5432,
            },
        },
        "Proxy": {
            "Type": "AWS::RDS::DBProxy",
            "Properties": {
                "DBProxyName": proxy_name,
                "EngineFamily": "POSTGRESQL",
                "RoleArn": {"Fn::GetAtt": ["ProxyRole", "Arn"]},
                "VpcSubnetIds": [s["SubnetIdentifier"] for s in subnet["Subnets"]],
                "VpcSecurityGroupIds": [{"Ref": "ProxySecurityGroup"}],
                "RequireTLS": True,
                "DebugLogging": True,
                "IdleClientTimeout": 16200,
                "Auth": [
                    {"AuthScheme": "SECRETS", "SecretArn": secret["ARN"], "IAMAuth": "DISABLED"}
                ],
            },
        },
        "TargetGroup": {
            "Type": "AWS::RDS::DBProxyTargetGroup",
            "DependsOn": ["DatabaseIngress"],
            "Properties": {
                "DBProxyName": {"Ref": "Proxy"},
                "TargetGroupName": "default",
                "DBClusterIdentifiers": [cluster["DBClusterIdentifier"]],
                "ConnectionPoolConfigurationInfo": {
                    "MaxConnectionsPercent": 80,
                    "MaxIdleConnectionsPercent": 80,
                    "ConnectionBorrowTimeout": 10,
                    "InitQuery": "SET statement_timeout = '5s'",
                },
            },
        },
    },
    "Outputs": {"Endpoint": {"Value": {"Fn::GetAtt": ["Proxy", "Endpoint"]}}},
}
plan = {
    "account": account,
    "region": env["AWS_REGION"],
    "runner_id": runner_id,
    "cluster": cluster["DBClusterIdentifier"],
    "database": env["AURORA_DATABASE"],
    "proxy_name": proxy_name,
    "stack_name": stack_name,
    "scope": "Temporary Proxy, IAM role and additive security-group rule. Existing cluster parameters unchanged.",
    "cleanup": "Stop tagged workload, drop only its isolated schema, delete this stack.",
}
(OUT / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
(OUT / "template.json").write_text(json.dumps(template, indent=2) + "\n")
if args.plan_only:
    print(json.dumps({"status": "PLAN_ONLY", "plan": str(OUT / "plan.json")}))
else:
    response = session.client("cloudformation").create_stack(
        StackName=stack_name,
        TemplateBody=json.dumps(template),
        Capabilities=["CAPABILITY_IAM"],
        TimeoutInMinutes=20,
        OnFailure="DELETE",
        Tags=[
            {"Key": "Project", "Value": "DAT432-V2-Spike"},
            {"Key": "Purpose", "Value": "TemporaryMidweekCalibration"},
        ],
    )
    receipt = {"stack": response["StackId"], "plan": str(OUT / "plan.json")}
    (OUT / "provision-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt))
