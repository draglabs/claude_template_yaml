"""What "Run it again" calls: the project's harness webhook, one POST, signed.

The signed string, so a project can verify a call:

    signature = hex( HMAC-SHA256( secret, timestamp + "." + body ) )

where `body` is the exact bytes sent and `timestamp` is the value of the X-QA-Timestamp header, whole seconds since
1970 as decimal digits. The headers are `X-QA-Timestamp: <timestamp>` and `X-QA-Signature: sha256=<signature>`. The
secret is in no body, address or sentence. Decides only: nothing here opens a connection or reads a clock.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Optional

from .answer import Answer

# The name, among a project's webhook secrets, of the one that signs the harness webhook's calls.
HARNESS_WEBHOOK_SECRET = "harness"
# The shortest secret that signs a call: a shorter one is never used.
SECRET_MIN = 16
SIGNATURE_HEADER, TIMESTAMP_HEADER = "X-QA-Signature", "X-QA-Timestamp"


@dataclass(frozen=True)
class Ask:
    project: str
    app: str
    commit: Optional[str]        # the app's deployed commit, or None when it is not known
    asked_by: str
    asked_at: str                # a time, "2026-12-03T07:00:00Z"


def body_of(ask: Ask) -> str:
    """The JSON the webhook is sent: exactly these five keys, in this order."""
    return json.dumps({"project": ask.project, "app": ask.app, "commit": ask.commit, "asked_by": ask.asked_by,
                       "asked_at": ask.asked_at}, separators=(",", ":"))


def signed_string(timestamp: str, body: str) -> bytes:
    return (timestamp + "." + body).encode("utf-8")


def signature(secret: str, timestamp: str, body: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), signed_string(timestamp, body), hashlib.sha256).hexdigest()


class Webhook:
    def ask(self, ask: Ask, now: float) -> Answer[bool]:
        """Calls the webhook once. A value of True when it took the request; else one sentence saying why not."""
        raise NotImplementedError
