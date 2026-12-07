"""The source-stop writer is a distinct IAM principal from approval and execution."""

from aurora_pg_scenarios.agenteats import source_stop_controller


class FakeSts:
    def __init__(self, arn: str):
        self.arn = arn

    def get_caller_identity(self):
        return {"Arn": self.arn}


class FakeSsm:
    def __init__(self):
        self.call = None

    def put_parameter(self, **kwargs):
        self.call = kwargs
        return {"Version": 1}


def test_the_configured_source_controller_can_create_but_not_overwrite_a_receipt():
    ssm = FakeSsm()
    version = source_stop_controller.record(
        sts_client=FakeSts("arn:aws:sts::123456789012:assumed-role/friday-source-controller/run-1"),
        ssm_client=ssm,
        expected_role_arn="arn:aws:iam::123456789012:role/friday-source-controller",
        parameter_name="/eval-skills/e1/source-stop-receipts/inc-1",
        incident_id="inc-1",
        source_id="checkout-release-controller",
        stopped_release="checkout-2026.08.3",
        replacement_release="checkout-known-good",
        controller="deployment/rollback",
        ttl_seconds=120,
        now_epoch=1000.0,
    )

    assert version == 1
    assert ssm.call["Overwrite"] is False
    assert ssm.call["Name"] == "/eval-skills/e1/source-stop-receipts/inc-1"
