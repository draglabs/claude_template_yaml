"""Board timestamps as epoch seconds."""
from __future__ import annotations

import calendar
import re
from datetime import datetime
from typing import Any, Optional


def _text(raw: Any) -> str:
    return raw.strip() if isinstance(raw, str) else ""


_TIME = re.compile(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?(Z|[+-]\d\d:?\d\d)?")


def parse_time(raw: Any) -> Optional[float]:
    """A board timestamp as epoch seconds, or None. Written for Python 3.9, whose fromisoformat
    refuses a trailing Z and a fraction that is not 3 or 6 digits. No zone means UTC."""
    found = _TIME.fullmatch(_text(raw))
    if not found:
        return None
    year, month, day, hour, minute, second, fraction, zone = found.groups()
    try:
        # The date must exist (a 60th second is allowed), so 31 February and 25 o'clock are not times.
        datetime(int(year), int(month), int(day), int(hour), int(minute), min(int(second or 0), 59))
        if int(second or 0) > 60:
            return None
        moment = calendar.timegm((int(year), int(month), int(day), int(hour), int(minute), int(second or 0), 0, 0, 0))
    except (ValueError, OverflowError):
        return None
    if zone and zone != "Z" and (int(zone[1:].replace(":", "")[:2]) > 23 or int(zone[1:].replace(":", "")[2:]) > 59):
        return None
    offset = 0
    if zone and zone != "Z":
        sign = -1 if zone[0] == "-" else 1
        digits = zone[1:].replace(":", "")
        offset = sign * (int(digits[:2]) * 3600 + int(digits[2:]) * 60)
    return float(moment - offset) + (int((fraction or "0")[:6].ljust(6, "0")) / 1e6)


