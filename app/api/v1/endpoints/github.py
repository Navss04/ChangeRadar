"""GitHub Webhook API Endpoint (Phase 19.3).

Receives GitHub webhook events with HMAC-SHA256 signature verification,
idempotent delivery handling, and repository isolation.
"""

import json
import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.exceptions import (
    RepositoryNotFoundError,
    WebhookConfigurationError,
    WebhookPayloadError,
    WebhookSignatureVerificationError,
)
from app.database import get_db
from app.services.github_webhook_service import (
    delivery_tracker,
    handle_github_webhook,
    verify_webhook_signature,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def process_github_webhook_request(
    raw_body: bytes,
    headers: Dict[str, str],
    db: Session,
) -> Dict[str, Any]:
    """Synchronous core processor for GitHub webhook requests."""
    signature_header = headers.get("x-hub-signature-256") or headers.get("X-Hub-Signature-256")
    delivery_id = headers.get("x-github-delivery") or headers.get("X-GitHub-Delivery")
    event_type = headers.get("x-github-event") or headers.get("X-GitHub-Event") or ""

    # 1. Signature Verification
    try:
        verify_webhook_signature(raw_body, signature_header)
    except WebhookConfigurationError as exc:
        logger.error("Webhook processing failed: GITHUB_WEBHOOK_SECRET is unconfigured.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GitHub webhook secret is not configured on the server.",
        ) from exc
    except WebhookSignatureVerificationError as exc:
        logger.warning("Rejected unauthorized webhook delivery %s: %s", delivery_id, exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Hub-Signature-256 signature.",
        ) from exc

    # 2. Payload Validation & Parsing
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.warning("Rejected malformed webhook JSON from delivery %s: %s", delivery_id, exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed JSON payload.",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a JSON object.",
        )

    # 3. Idempotency Check (Duplicate Delivery Prevention)
    if delivery_id and delivery_tracker.is_duplicate(delivery_id):
        logger.info("Ignoring duplicate webhook delivery %s", delivery_id)
        return {
            "status": "duplicate",
            "delivery_id": delivery_id,
            "message": "Delivery already processed.",
        }

    # 4. Dispatch Event
    try:
        result = handle_github_webhook(
            event_type=event_type,
            delivery_id=delivery_id,
            payload=payload,
            db=db,
        )
        return result
    except RepositoryNotFoundError as exc:
        logger.warning("Webhook received for unregistered repository: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except WebhookPayloadError as exc:
        logger.warning("Invalid webhook payload structure for delivery %s: %s", delivery_id, exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/webhook",
    summary="GitHub Webhook Receiver",
    status_code=status.HTTP_200_OK,
)
async def github_webhook_endpoint(
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Receive and securely process GitHub webhook events.

    Verifies the HMAC-SHA256 signature via X-Hub-Signature-256 using GITHUB_WEBHOOK_SECRET,
    enforces delivery idempotency using X-GitHub-Delivery, and synchronizes pull request events.
    """
    raw_body = await request.body()
    return process_github_webhook_request(
        raw_body=raw_body,
        headers=dict(request.headers),
        db=db,
    )
