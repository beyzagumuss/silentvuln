import json

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ticketing.auth import require_admin
from ticketing.models import User
from ticketing.webhooks import WebhookSigningDisabled, sign

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/test")
def send_test_webhook(request: Request, admin: User = Depends(require_admin)):
    body = json.dumps({"event": "ping", "sent_by": admin.id}, separators=(",", ":"))
    try:
        signature = sign(body.encode(), request.app.state.settings)
    except WebhookSigningDisabled as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    return {"body": body, "signature": signature}
