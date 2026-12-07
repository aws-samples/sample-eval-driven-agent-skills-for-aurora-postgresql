"""The hosted sign-in wears AgentEats' dark theme, taken from the app's own stylesheet.

The editor template's `WorkshopManagedLoginBranding` carries only the values that differ from
Cognito's defaults. Each colour here is read from `agenteats-app/src/styles.css`'s dark tokens,
so a token the app changes and the sign-in does not follow fails. The two assets must be the
repository's files, and Cognito refuses a logo whose width:height is outside 1:1 to 4:1 (seen on
8 November 2026), which would fail every event's stack.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path

import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
BRANDING = TEMPLATE["Resources"]["WorkshopManagedLoginBranding"]["Properties"]
LOGO = ROOT / "deploy/cognito-branding/form-logo.svg"
FAVICON = ROOT / "agenteats-app/public/favicon.svg"

# Cognito setting path -> the app's dark token it must equal.
COLOURS = {
    "components.pageBackground.darkMode.color": "canvas",
    "components.form.darkMode.backgroundColor": "tile",
    "components.form.darkMode.borderColor": "line",
    "components.pageText.darkMode.headingColor": "ink",
    "components.pageText.darkMode.bodyColor": "ink-2",
    "components.pageText.darkMode.descriptionColor": "ink-3",
    "components.primaryButton.darkMode.defaults.backgroundColor": "accent",
    "components.primaryButton.darkMode.defaults.textColor": "on-accent",
    "components.primaryButton.darkMode.hover.backgroundColor": "accent-strong",
    "components.alert.darkMode.error.borderColor": "fail",
    "componentClasses.input.darkMode.defaults.borderColor": "line-strong",
    "componentClasses.link.darkMode.defaults.textColor": "accent-ink",
    "componentClasses.focusState.darkMode.borderColor": "focus",
    "componentClasses.statusIndicator.darkMode.success.indicatorColor": "proven",
    "componentClasses.statusIndicator.darkMode.error.indicatorColor": "fail",
}


def dark_tokens() -> dict[str, str]:
    css = (ROOT / "agenteats-app/src/styles.css").read_text()
    block = css.split(':root[data-theme="dark"] {', 1)[1].split("\n}", 1)[0]
    return dict(re.findall(r"--color-([a-z0-9-]+):\s*(#[0-9a-fA-F]{6});", block))


def setting(path: str):
    node = BRANDING["Settings"]
    for key in path.split("."):
        node = node[key]
    return node


def asset(category: str) -> bytes:
    found = [a for a in BRANDING["Assets"] if a["Category"] == category]
    assert len(found) == 1, f"one {category} asset, found {len(found)}"
    assert (found[0]["ColorMode"], found[0]["Extension"]) == ("DARK", "SVG")
    return base64.b64decode(found[0]["Bytes"])


def test_the_sign_in_is_themed_not_cognitos_default():
    assert BRANDING["UseCognitoProvidedValues"] is False
    assert setting("categories.global.colorSchemeMode") == "DARK"
    assert setting("components.form.logo.enabled") is True


def test_every_colour_is_the_apps_dark_token():
    tokens = dark_tokens()
    assert len(tokens) > 20, "the stylesheet's dark block was not found"
    for path, token in COLOURS.items():
        assert setting(path) == tokens[token].lower().lstrip("#") + "ff", f"{path} != {token}"


def test_the_assets_are_the_repository_files():
    assert asset("FORM_LOGO") == LOGO.read_bytes()
    assert asset("FAVICON_SVG") == FAVICON.read_bytes()
    assert setting("components.favicon.enabledTypes") == ["SVG"]


def test_the_logo_fits_cognitos_logo_ratio():
    view_box = re.search(rb'viewBox="0 0 ([0-9.]+) ([0-9.]+)"', LOGO.read_bytes())
    assert view_box, "the logo needs a viewBox for Cognito to measure"
    width, height = (float(v) for v in view_box.groups())
    assert 1 <= width / height <= 4
