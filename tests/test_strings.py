"""UI text must render: HA parses translations as ICU messages."""

import json
import re

import yaml
from pathlib import Path

COMPONENT = Path(__file__).parent.parent / "custom_components" / "hledger"
# Placeholders HA fills in, and where. Anything else in braces is a bug.
ALLOWED_PLACEHOLDERS = {"issues": {"name", "accounts"}, "exceptions": {"name", "accounts"}}


def strings():
    return json.loads((COMPONENT / "strings.json").read_text())


def walk(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk(value, (*path, key))
    else:
        yield path, node


def test_no_markup_characters():
    """'<address>' made HA show 'Translation error: UNCLOSED_TAG' instead of the text."""
    bad = [(".".join(p), s) for p, s in walk(strings()) if "<" in s or ">" in s]
    assert bad == []


def test_placeholders_are_known():
    for path, text in walk(strings()):
        found = set(re.findall(r"\{(\w+)\}", text))
        allowed = ALLOWED_PLACEHOLDERS.get(path[0], set())
        assert found <= allowed, f"{'.'.join(path)}: {found - allowed}"


def test_english_translation_matches_strings():
    assert json.loads((COMPONENT / "translations" / "en.json").read_text()) == strings()


def test_every_action_field_has_text():
    """services.yaml fields need a name and description in strings.json, or the UI shows keys."""
    actions = yaml.safe_load((COMPONENT / "services.yaml").read_text())
    text = strings()["services"]
    for action, spec in actions.items():
        assert text[action]["name"] and text[action]["description"]
        for field in spec["fields"]:
            assert text[action]["fields"][field]["name"], field
            assert text[action]["fields"][field]["description"], field
        assert set(text[action]["fields"]) == set(spec["fields"])


def test_every_exception_has_a_message():
    source = (COMPONENT / "services.py").read_text()
    used = set(re.findall(r'_error\("(\w+)"', source))
    assert used == {"entry_not_found", "entry_not_loaded", "unknown_accounts", "begin_not_before_end"}
    assert used <= set(strings()["exceptions"])


def test_action_icon():
    icons = json.loads((COMPONENT / "icons.json").read_text())
    assert icons["services"]["balance"]["service"].startswith("mdi:")
