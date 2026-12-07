"""The console route: the names the AWS console links use, for verified sign-in only."""

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import build, folder_for, get

CLUSTER = "arn:aws:rds:eu-west-1:123456789012:cluster:eval-skills-e1-cluster"
ENVIRONMENT = {
    "AURORA_CLUSTER_ARN": CLUSTER,
    "AURORA_WRITER_INSTANCE_ID": "eval-skills-e1-writer",
    "MIDWEEK_PROXY_NAME": "eval-skills-e1-midweek",
    "AWS_REGION": "us-east-1",
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    app = build(monkeypatch, tmp_path)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield opened


@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_the_console_names_need_the_verified_participant(client, overrides):
    folder_for(client, "midweek")
    assert get(client, "console", "midweek", **overrides).status_code in {401, 403}


def test_midweek_gets_the_region_of_its_cluster_the_writer_and_the_proxy(client):
    answer = get(client, "console", "midweek")
    assert answer.status_code == 200
    assert answer.json() == {
        "schema_version": "console-v1",
        "region": "eu-west-1",
        "cluster": "eval-skills-e1-cluster",
        "writer": "eval-skills-e1-writer",
        "proxy": "eval-skills-e1-midweek",
    }


@pytest.mark.parametrize("lab", ["friday", "superbowl"])
def test_the_other_labs_get_no_proxy(client, lab):
    view = get(client, "console", lab).json()
    assert view["proxy"] is None
    assert view["writer"] == "eval-skills-e1-writer"


def test_the_console_answers_before_the_lab_is_initialised(client):
    assert get(client, "console", "friday").status_code == 200


def test_an_unknown_lab_is_not_found(client):
    assert get(client, "console", "saturday").status_code == 404


def test_the_region_falls_back_to_the_environment_without_a_cluster(client, monkeypatch):
    monkeypatch.delenv("AURORA_CLUSTER_ARN")
    view = get(client, "console", "midweek").json()
    assert (view["region"], view["cluster"]) == ("us-east-1", None)


@pytest.mark.parametrize(
    "setting", ["", "has space", "x" * 64, "ends/slash", "-leads-with-hyphen", "a;b"]
)
def test_a_malformed_name_is_left_out_rather_than_repeated(client, monkeypatch, setting):
    monkeypatch.setenv("AURORA_WRITER_INSTANCE_ID", setting)
    monkeypatch.setenv("MIDWEEK_PROXY_NAME", setting)
    view = get(client, "console", "midweek").json()
    assert (view["writer"], view["proxy"]) == (None, None)


def test_a_malformed_region_and_cluster_are_left_out(client, monkeypatch):
    monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:aws:rds:nowhere")
    monkeypatch.setenv("AWS_REGION", "../../etc")
    view = get(client, "console", "midweek").json()
    assert (view["region"], view["cluster"]) == (None, None)
