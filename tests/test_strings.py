"""UI text must render: HA parses translations as ICU messages."""

import json
import re
from pathlib import Path

COMPONENT = Path(__file__).parent.parent / "custom_components" / "hledger"
# Placeholders HA fills in, and where. Anything else in braces is a bug.
ALLOWED_PLACEHOLDERS = {"issues": {"name", "accounts"}}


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
