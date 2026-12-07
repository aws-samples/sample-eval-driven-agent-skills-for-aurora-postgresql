"""The own-account page's deploy steps never select a revision whose template logs secrets."""

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PAGE = REPO / "docs" / "run-in-your-own-account.md"
TEMPLATE = Path("deploy/templates/eval-skills-code-editor.yml")
OCTOBER_TAG = "own-account-2026-10-30"
FIXED = "This revision includes the SecretReader fix."

# The shape of the Code Editor template before the SecretReader log fix: the SecretReader
# answered with AWS's cfnresponse, which prints the whole response body, secret included, to the
# function's log.
PRE_FIX_TEMPLATE = """\
Resources:
  SecretReader:
    Type: AWS::Lambda::Function
    Properties:
      Code:
        ZipFile: |
          import cfnresponse
          def lambda_handler(event, context):
              cfnresponse.send(event, context, cfnresponse.SUCCESS, value, noEcho=True)
"""


def deploy_section(page: str) -> str:
    start = page.index("\n## Start from the event archive")
    end = page.index("\n### Accounts that patch new instances")
    return page[start:end]


def shell_blocks(section: str) -> list[str]:
    """Every fenced block, whatever language it names, so a step cannot hide behind ``sh``."""
    return re.findall(r"```[\w-]*\n(.*?)```", section, flags=re.DOTALL)


def template_check(section: str) -> str:
    checks = [block.strip() for block in shell_blocks(section) if str(TEMPLATE) in block]
    assert len(checks) == 1, "the deploy steps should give exactly one template check"
    return checks[0]


def run_check(command: str, root: Path) -> str:
    done = subprocess.run(
        ["bash", "-c", command], cwd=root, capture_output=True, text=True, check=False
    )
    return done.stdout.strip()


def commands_naming(section: str, ref: str) -> list[str]:
    """Every shell command in the steps that names ``ref``, however it selects it."""
    return [block for block in shell_blocks(section) if ref in block]


def test_the_steps_check_out_no_revision_that_logs_secrets() -> None:
    section = deploy_section(PAGE.read_text())
    assert commands_naming(section, OCTOBER_TAG) == []


@pytest.mark.parametrize(
    "command",
    [
        f"git checkout {OCTOBER_TAG}",
        f"git checkout tags/{OCTOBER_TAG}",
        f"git switch --detach {OCTOBER_TAG}",
        f"git checkout -b mine {OCTOBER_TAG}",
    ],
)
@pytest.mark.parametrize("fence", ["bash", "sh", "shell", "console", ""])
def test_a_page_that_selects_the_october_tag_is_caught(command: str, fence: str) -> None:
    synthetic = f"```bash\ngit clone x && cd x\n```\n\n```{fence}\n{command}\n```\n"
    assert commands_naming(synthetic, OCTOBER_TAG)


def test_the_template_check_passes_the_template_this_checkout_would_package() -> None:
    command = template_check(deploy_section(PAGE.read_text()))
    assert run_check(command, REPO) == FIXED


def test_the_template_check_refuses_a_template_from_before_the_fix(tmp_path: Path) -> None:
    command = template_check(deploy_section(PAGE.read_text()))
    (tmp_path / TEMPLATE).parent.mkdir(parents=True)
    (tmp_path / TEMPLATE).write_text(PRE_FIX_TEMPLATE)
    assert run_check(command, tmp_path) == ""


def test_the_archive_route_runs_the_check_before_deploying() -> None:
    page = PAGE.read_text()
    archive = page[page.index("## Start from the event archive") : page.index("## Deploy")]
    assert "Run the check in step 2" in archive


def test_the_cleanup_note_names_affected_stacks_by_template_not_by_date() -> None:
    page = PAGE.read_text()
    cleanup = page[page.index("## Tear down") : page.index("## Adapt it to your own data")]
    assert "SecretReaderLogs" in cleanup
    assert "step 2 under **Deploy**" in cleanup
    assert "deployed before 9 November 2026" not in cleanup
