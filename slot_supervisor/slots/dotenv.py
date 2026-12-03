"""Writing a slot's env file so that compose's dotenv reader returns each value exactly.

Compose reads this file for the slot and again for a builder's deploy
(`--env-file`). Its reader, as understood here (unverified against real
compose; tests/test_dotenv.py has a model of the grammar this is written to):

- a bare value runs to the end of the line, loses a trailing ` #comment`, is trimmed
  and has `$` interpolated;
- a '...' value is literal: no escapes, no interpolation;
- a "..." value has \\n \\r and `\\x` (any x but `$`) unescaped, and `$` interpolated, so
  `\\$` is a literal dollar;
- the closing quote is the first quote not preceded by a backslash, and quote characters
  at either end of what is between are trimmed.

Which form a value gets, in order:
1. bare, when it is non-empty and only letters, digits and `_ . / : @ % + , -`;
2. '...', when it holds no ' and does not end in a backslash;
3. "...", with \\ \" and \$ escaped, when it ends in neither a backslash nor a ".

A value that fits none (it ends in a backslash, or holds ' and ends in ") cannot be carried
exactly, and the template check refuses it in `env`. A line break or other control character
is refused everywhere.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict

BARE_RE = re.compile(r"[A-Za-z0-9_./:@%+,-]+")


def dotenv_value(value: str) -> str:
    if any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in value):
        raise ValueError("an env file value cannot hold a line break or other control character")
    if BARE_RE.fullmatch(value):
        return value
    if value.endswith("\\"):
        raise ValueError("an env file value cannot end in a backslash")
    if "'" not in value:
        return "'" + value + "'"
    if value.endswith('"'):
        raise ValueError("an env file value holding ' cannot end in \"")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


def dotenv_text(env: Dict[str, str]) -> str:
    return "".join("%s=%s\n" % (name, dotenv_value(value)) for name, value in sorted(env.items()))
