r"""Writing a slot's env files so that compose's dotenv reader returns each value exactly.

Compose reads these files for a builder's deploy (`--env-file`). Its reader, as QA
read it back with real compose 5.5.1 (`docker compose config`), and as tests/test_dotenv.py
models it:

- a bare value runs to the end of the line, loses a trailing ` #comment`, is trimmed
  and has `$` interpolated;
- a '...' value is literal: no escapes, no interpolation; the closing quote is the first `'`
  not preceded by a backslash;
- a "..." value has `\x` unescaped (and \n, \r), `$` interpolated (so `\$` is a literal dollar),
  and a backslash escapes the next character, so a `"` after an escaped backslash closes it.

Which form a value gets, in order:
1. bare, when it is non-empty and only letters, digits and `_ . / : @ % + , -`;
2. '...', when it holds no ' and does not end in a backslash;
3. "...", with \\ \" and \$ escaped. This carries every other value, one ending in a backslash
   or a quote included.

A line break or other control character (NUL cannot be carried in an environment at all) is
refused; a tab is carried, quoted.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict

BARE_RE = re.compile(r"[A-Za-z0-9_./:@%+,-]+")


def _refused(c: str) -> bool:
    return c != "\t" and unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp")


def dotenv_value(value: str) -> str:
    if any(_refused(c) for c in value):
        raise ValueError("an env file value cannot hold a line break or other control character")
    if BARE_RE.fullmatch(value):
        return value
    if "'" not in value and not value.endswith("\\"):
        return "'" + value + "'"
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


def dotenv_text(env: Dict[str, str]) -> str:
    return "".join("%s=%s\n" % (name, dotenv_value(value)) for name, value in sorted(env.items()))
