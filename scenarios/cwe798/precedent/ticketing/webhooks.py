"""Signatures for outgoing webhook calls."""

import hashlib
import hmac

from ticketing.config import Settings


class WebhookSigningDisabled(RuntimeError):
    pass


def sign(body: bytes, settings: Settings) -> str:
    secret = settings.webhook_signing_secret
    if not secret:
        raise WebhookSigningDisabled("TICKETING_WEBHOOK_SIGNING_SECRET is not set")
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"
