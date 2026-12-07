"""The discovery stack: an echo code-based evaluator and the role Evaluations runs as.

The echo Lambda stores what the service sends it, so Part 2 can build C against the real
payload. The evaluation role carries the documented minimum (read the agent's logs, invoke
the evaluator) plus decryption of the experiment's log key and writing the results group.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
ECHO_ROLE_NAME = "dat432-mee-echo-evaluator"
ECHO_FUNCTION_NAME = "dat432-mee-echo-evaluator"
EVALUATION_ROLE_NAME = "dat432-mee-evaluation"
LOGS = "arn:aws:logs:us-east-1:${AWS::AccountId}:log-group:"


def _role(name: str, service: str, policy: str, statements: list[dict]) -> dict:
    trust: dict = {"Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}
    if service == "bedrock-agentcore.amazonaws.com":
        trust["Condition"] = {"StringEquals": {"aws:SourceAccount": {"Ref": "AWS::AccountId"}}}
    return {
        "Type": "AWS::IAM::Role",
        "Properties": {
            "RoleName": name,
            "AssumeRolePolicyDocument": {"Version": "2012-10-17", "Statement": [trust]},
            "Policies": [
                {
                    "PolicyName": policy,
                    "PolicyDocument": {"Version": "2012-10-17", "Statement": statements},
                }
            ],
        },
    }


def template(*, archive_bucket: str, archive_key_arn: str, logs_key_arn: str) -> dict:
    """The discovery stack's CloudFormation template, with the echo code inline."""
    code = (HERE / "echo_evaluator.py").read_text()
    if len(code) > 4096:
        raise ValueError("Inline Lambda code is limited to 4096 characters")
    function_arn = {"Fn::GetAtt": ["EchoFunction", "Arn"]}
    echo_statements = [
        {
            "Effect": "Allow",
            "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
            "Resource": {"Fn::Sub": f"{LOGS}/aws/lambda/{ECHO_FUNCTION_NAME}:*"},
        },
        {
            "Effect": "Allow",
            "Action": "s3:PutObject",
            "Resource": f"arn:aws:s3:::{archive_bucket}/echo/*",
        },
        {"Effect": "Allow", "Action": "kms:GenerateDataKey", "Resource": archive_key_arn},
    ]
    evaluation_statements = [
        {"Effect": "Allow", "Action": "logs:DescribeLogGroups", "Resource": "*"},
        {
            "Effect": "Allow",
            "Action": "logs:StartQuery",
            "Resource": [
                {"Fn::Sub": f"{LOGS}/aws/bedrock-agentcore/runtimes/agenteats_mee-*"},
                {"Fn::Sub": f"{LOGS}aws/spans"},
                {"Fn::Sub": f"{LOGS}aws/spans:*"},
            ],
        },
        {"Effect": "Allow", "Action": "logs:GetQueryResults", "Resource": "*"},
        {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": logs_key_arn},
        {
            "Effect": "Allow",
            "Action": ["lambda:InvokeFunction", "lambda:GetFunction"],
            "Resource": function_arn,
        },
        {
            "Effect": "Allow",
            "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
            "Resource": {"Fn::Sub": f"{LOGS}/aws/bedrock-agentcore/evaluations/*"},
        },
    ]
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "DAT432 managed evaluation experiment only: echo evaluator for discovery.",
        "Resources": {
            "EchoLogs": {
                "Type": "AWS::Logs::LogGroup",
                "Properties": {
                    "LogGroupName": f"/aws/lambda/{ECHO_FUNCTION_NAME}",
                    "RetentionInDays": 3,
                },
            },
            "EchoRole": _role(
                ECHO_ROLE_NAME, "lambda.amazonaws.com", "store-echo", echo_statements
            ),
            "EchoFunction": {
                "Type": "AWS::Lambda::Function",
                "DependsOn": "EchoLogs",
                "Properties": {
                    "FunctionName": ECHO_FUNCTION_NAME,
                    "Runtime": "python3.13",
                    "Architectures": ["arm64"],
                    "Handler": "index.handler",
                    "Role": {"Fn::GetAtt": ["EchoRole", "Arn"]},
                    "Timeout": 60,
                    "MemorySize": 512,
                    "Environment": {
                        "Variables": {
                            "ARCHIVE_BUCKET": archive_bucket,
                            "ARCHIVE_KEY_ARN": archive_key_arn,
                        }
                    },
                    "Code": {"ZipFile": code},
                },
            },
            "EchoInvokePermission": {
                "Type": "AWS::Lambda::Permission",
                "Properties": {
                    "FunctionName": {"Ref": "EchoFunction"},
                    "Action": "lambda:InvokeFunction",
                    "Principal": "bedrock-agentcore.amazonaws.com",
                    "SourceAccount": {"Ref": "AWS::AccountId"},
                },
            },
            "EvaluationRole": _role(
                EVALUATION_ROLE_NAME,
                "bedrock-agentcore.amazonaws.com",
                "evaluate-experiment-sessions",
                evaluation_statements,
            ),
        },
        "Outputs": {
            "EchoFunctionArn": {"Value": function_arn},
            "EvaluationRoleArn": {"Value": {"Fn::GetAtt": ["EvaluationRole", "Arn"]}},
        },
    }
