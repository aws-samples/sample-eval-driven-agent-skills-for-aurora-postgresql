"""Signing in to AgentEats takes one paste: Username arrives filled, the password is easy to copy.

On the 9 November test event, testers typed the output names AgentEatsUsername and
AgentEatsPassword into the sign-in form. The app now passes the workshop's one sign-in name as
Cognito's login_hint, so managed login fills Username; Event outputs say to enter values, not
names; and the generated password has no look-alike characters for a participant reading it
off a second screen.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]


def load(name: str) -> dict:
    text = (ROOT / "deploy/templates" / name).read_text()
    # S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
    return yaml.load(text, Loader=TemplateLoader)  # noqa: S506


EDITOR = load("eval-skills-code-editor.yml")["Resources"]
MAIN = load("eval-skills-main.yml")["Outputs"]


def association_script() -> str:
    commands = EDITOR["WorkshopAuthConfiguration"]["Properties"]["Parameters"]["commands"]
    return commands[0]["Sub"][0]


def test_the_sign_in_name_comes_from_the_secret_the_password_is_set_from() -> None:
    script = association_script()
    assert 'username="$(jq -r .username <<<"$secret_json")"' in script
    assert "-e '/^AGENTEATS_SIGN_IN_USERNAME=/d'" in script, "a rerun replaces the line"
    assert "\nAGENTEATS_SIGN_IN_USERNAME=$username\n" in script
    assert script.index("AGENTEATS_SIGN_IN_USERNAME=$username") < script.index(
        "admin-set-user-password"
    )


def test_a_bootstrap_rerun_keeps_the_sign_in_name() -> None:
    files = EDITOR["CodeEditorLaunchTemplate"]["Metadata"]["AWS::CloudFormation::Init"]["config"]
    bootstrap = files["files"]["/usr/local/sbin/eval-skills-bootstrap"]["content"]["Sub"]
    kept = bootstrap.split("awk '/^(", 1)[1].split(")=/'", 1)[0].split("|")
    assert "AGENTEATS_SIGN_IN_USERNAME" in kept


def test_the_password_has_no_look_alikes_and_meets_the_pool_policy() -> None:
    generate = EDITOR["AgentEatsCredentials"]["Properties"]["GenerateSecretString"]
    policy = EDITOR["WorkshopUserPool"]["Properties"]["Policies"]["PasswordPolicy"]
    assert set("0O1Il") <= set(generate["ExcludeCharacters"])
    assert generate["ExcludePunctuation"] is True and policy["RequireSymbols"] is False
    assert generate["RequireEachIncludedType"] is True
    assert policy["RequireLowercase"] and policy["RequireUppercase"] and policy["RequireNumbers"]
    assert generate["PasswordLength"] >= policy["MinimumLength"]


def test_event_outputs_say_to_enter_values_not_names() -> None:
    username = MAIN["AgentEatsUsername"]["Description"]
    password = MAIN["AgentEatsPassword"]["Description"]
    assert "not its name" in username and "Username" in username
    assert "Paste" in password and "copy icon" in password and "Password" in password
