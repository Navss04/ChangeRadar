"""GitHub Webhook Service with HMAC-SHA256 Verification and Idempotent Dispatch (Phase 19.3).

Processes GitHub webhook events (pull_request: opened, synchronize, reopened, closed)
with constant-time signature verification, duplicate delivery detection, and repository isolation.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import (
    RepositoryNotFoundError,
    WebhookConfigurationError,
    WebhookPayloadError,
    WebhookSignatureVerificationError,
)
from app.models.pull_request import PullRequest
from app.models.repository import Repository
from app.services.pull_request_service import (
    _parse_github_datetime,
    upsert_pull_request_record,
)
from app.services.pr_analysis_service import run_pr_analysis

logger = logging.getLogger(__name__)


def verify_webhook_signature(
    raw_body: bytes,
    signature_header: Optional[str],
    secret: Optional[str] = None,
) -> bool:
    """Verify GitHub webhook payload HMAC-SHA256 signature using constant-time comparison.

    Args:
        raw_body: Raw bytes of the HTTP request body.
        signature_header: Content of the 'X-Hub-Signature-256' header (e.g. 'sha256=...').
        secret: Optional webhook secret override; defaults to settings.GITHUB_WEBHOOK_SECRET.

    Returns:
        bool: True if signature is valid.

    Raises:
        WebhookConfigurationError: If GITHUB_WEBHOOK_SECRET is not configured on the backend.
        WebhookSignatureVerificationError: If the header is missing, malformed, or invalid.
    """
    configured_secret = secret if secret is not None else settings.GITHUB_WEBHOOK_SECRET
    if not configured_secret or not configured_secret.strip():
        logger.error("GitHub webhook processing attempted without GITHUB_WEBHOOK_SECRET configured.")
        raise WebhookConfigurationError("GITHUB_WEBHOOK_SECRET is not configured on the backend.")

    if not signature_header or not signature_header.strip():
        raise WebhookSignatureVerificationError("Missing required X-Hub-Signature-256 header.")

    clean_header = signature_header.strip()
    if not clean_header.startswith("sha256="):
        raise WebhookSignatureVerificationError("Invalid X-Hub-Signature-256 format. Expected 'sha256=<hex>'.")

    received_hex = clean_header.removeprefix("sha256=").strip()

    expected_hex = hmac.new(
        configured_secret.strip().encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    # Constant-time comparison to prevent timing attacks
    if not hmac.compare_digest(expected_hex, received_hex):
        raise WebhookSignatureVerificationError("Invalid HMAC-SHA256 signature.")

    return True


class WebhookDeliveryTracker:
    """Thread-safe bounded memory tracker for X-GitHub-Delivery IDs to enforce idempotency."""

    def __init__(self, max_entries: int = 5000):
        self._seen: set[str] = set()
        self._order: List[str] = []
        self._max_entries = max_entries
        self._lock = threading.Lock()

    def is_duplicate(self, delivery_id: Optional[str]) -> bool:
        """Check if delivery ID has already been recorded."""
        if not delivery_id:
            return False
        with self._lock:
            return delivery_id in self._seen

    def record_delivery(self, delivery_id: Optional[str]) -> None:
        """Record a delivery ID, evicting oldest entries when capacity is reached."""
        if not delivery_id:
            return
        with self._lock:
            if delivery_id in self._seen:
                return
            self._seen.add(delivery_id)
            self._order.append(delivery_id)
            if len(self._order) > self._max_entries:
                evicted = self._order.pop(0)
                self._seen.discard(evicted)

    def reset(self) -> None:
        """Clear all tracked delivery IDs (primarily for testing)."""
        with self._lock:
            self._seen.clear()
            self._order.clear()


# Global singleton delivery tracker
delivery_tracker = WebhookDeliveryTracker()


def find_repository_for_webhook(payload_repo: Dict[str, Any], db: Session) -> Optional[Repository]:
    """Resolve the matching registered Repository in ChangeRadar for a webhook payload."""
    if not payload_repo or not isinstance(payload_repo, dict):
        return None

    repo_name = payload_repo.get("name")
    owner_info = payload_repo.get("owner")
    owner: Optional[str] = None
    if isinstance(owner_info, dict):
        owner = owner_info.get("login")
    elif isinstance(owner_info, str):
        owner = owner_info

    full_name = payload_repo.get("full_name")  # e.g. "psf/requests"
    html_url = payload_repo.get("html_url")
    clone_url = payload_repo.get("clone_url")

    # 1. Match by owner and repo name (case-insensitive)
    if owner and repo_name:
        match = (
            db.query(Repository)
            .filter(
                func.lower(Repository.name) == repo_name.lower(),
                func.lower(Repository.owner) == owner.lower(),
            )
            .first()
        )
        if match:
            return match

    # 2. Match by URL variants
    candidate_urls: List[str] = []
    if html_url:
        u = html_url.rstrip("/")
        candidate_urls.extend([u, f"{u}.git"])
    if clone_url:
        u = clone_url.rstrip("/")
        candidate_urls.extend([u, f"{u}.git"])
    if full_name:
        candidate_urls.extend([
            f"https://github.com/{full_name}",
            f"https://github.com/{full_name}.git",
            f"http://github.com/{full_name}",
            f"http://github.com/{full_name}.git",
        ])

    if candidate_urls:
        lower_candidates = [c.lower() for c in candidate_urls]
        match = (
            db.query(Repository)
            .filter(func.lower(Repository.url).in_(lower_candidates))
            .first()
        )
        if match:
            return match

    # 3. Match by name only if unique in database
    if repo_name:
        named_repos = (
            db.query(Repository)
            .filter(func.lower(Repository.name) == repo_name.lower())
            .all()
        )
        if len(named_repos) == 1:
            return named_repos[0]

    return None


def handle_github_webhook(
    event_type: str,
    delivery_id: Optional[str],
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Dispatch and process incoming GitHub webhook event.

    Supported events:
    - ping: returns pong
    - pull_request: handles opened, synchronize, reopened, closed

    Returns:
        dict: Structured processing result.
    """
    clean_event = (event_type or "").strip().lower()

    # 1. Handle ping event from GitHub webhook setup
    if clean_event == "ping":
        if delivery_id:
            delivery_tracker.record_delivery(delivery_id)
        return {
            "status": "ok",
            "event": "ping",
            "message": "pong",
            "delivery_id": delivery_id,
        }

    # 2. Ignore non-pull_request events gracefully
    if clean_event != "pull_request":
        if delivery_id:
            delivery_tracker.record_delivery(delivery_id)
        return {
            "status": "ignored",
            "event": clean_event,
            "message": f"Event '{clean_event}' ignored. ChangeRadar currently tracks 'pull_request' events.",
            "delivery_id": delivery_id,
        }

    # 3. Validate pull_request payload structure
    action = payload.get("action")
    if not action or not isinstance(action, str):
        raise WebhookPayloadError("Missing or invalid 'action' field in pull_request payload.")

    pr_obj = payload.get("pull_request")
    if not pr_obj or not isinstance(pr_obj, dict):
        raise WebhookPayloadError("Missing or invalid 'pull_request' object in webhook payload.")

    repo_obj = payload.get("repository")
    if not repo_obj or not isinstance(repo_obj, dict):
        raise WebhookPayloadError("Missing or invalid 'repository' object in webhook payload.")

    # 4. Resolve registered repository
    repo = find_repository_for_webhook(repo_obj, db)
    if not repo:
        repo_name = repo_obj.get("full_name") or repo_obj.get("name") or "unknown"
        raise RepositoryNotFoundError(
            f"Repository '{repo_name}' is not registered in ChangeRadar."
        )

    # 5. Process PR actions
    supported_actions = ("opened", "synchronize", "reopened", "closed")
    if action not in supported_actions:
        if delivery_id:
            delivery_tracker.record_delivery(delivery_id)
        return {
            "status": "ignored",
            "action": action,
            "pr_number": pr_obj.get("number"),
            "repository_id": repo.id,
            "message": f"PR action '{action}' is not tracked.",
            "delivery_id": delivery_id,
        }

    pr_num = pr_obj.get("number")
    if not pr_num or not isinstance(pr_num, int):
        raise WebhookPayloadError("Invalid or missing pull_request 'number'.")

    base = pr_obj.get("base") or {}
    head = pr_obj.get("head") or {}
    user = pr_obj.get("user") or {}

    raw_state = pr_obj.get("state", "open").lower()
    merged = bool(pr_obj.get("merged", False))
    merged_at = _parse_github_datetime(pr_obj.get("merged_at"))

    if action == "closed":
        resolved_state = "merged" if (merged or merged_at is not None) else "closed"
    elif action in ("opened", "synchronize", "reopened"):
        resolved_state = "open"
    else:
        resolved_state = "merged" if (merged or merged_at is not None) else raw_state

    pr_data = {
        "pr_number": pr_num,
        "github_pr_id": pr_obj.get("id"),
        "title": pr_obj.get("title") or f"PR #{pr_num}",
        "description": pr_obj.get("body"),
        "author": user.get("login"),
        "state": resolved_state,
        "base_branch": base.get("ref") or "main",
        "base_sha": base.get("sha") or "",
        "head_branch": head.get("ref") or "feature",
        "head_sha": head.get("sha") or "",
        "html_url": pr_obj.get("html_url"),
        "draft": bool(pr_obj.get("draft", False)),
        "mergeable": pr_obj.get("mergeable"),
        "merged_at": merged_at,
        "created_at": _parse_github_datetime(pr_obj.get("created_at")),
        "updated_at": _parse_github_datetime(pr_obj.get("updated_at")),
    }

    pr_record, head_sha_changed = upsert_pull_request_record(repo.id, pr_data, db)

    # 6. Trigger deterministic PR analysis for active actions (opened, synchronize, reopened)
    analysis_data: Optional[Dict[str, Any]] = None
    analysis_error: Optional[str] = None
    if action in ("opened", "synchronize", "reopened"):
        try:
            analysis = run_pr_analysis(
                repo_id=repo.id,
                pr_number=pr_num,
                db=db,
                force=head_sha_changed,
            )
            analysis_data = {
                "id": analysis.id,
                "status": analysis.status,
                "policy_status": analysis.policy_status,
                "overall_risk": analysis.overall_risk,
                "risk_score": analysis.risk_score,
            }
        except Exception as exc:
            logger.warning(
                "PR analysis for repo %s PR #%d failed during webhook processing: %s",
                repo.name,
                pr_num,
                exc,
            )
            analysis_error = str(exc)

    # 7. Mark delivery as recorded
    if delivery_id:
        delivery_tracker.record_delivery(delivery_id)

    logger.info(
        "Successfully processed GitHub webhook: %s PR #%d on repo %s (state=%s, head_changed=%s)",
        action,
        pr_num,
        repo.name,
        pr_record.state,
        head_sha_changed,
    )

    return {
        "status": "processed",
        "action": action,
        "repository_id": repo.id,
        "pr_number": pr_num,
        "state": pr_record.state,
        "head_sha_changed": head_sha_changed,
        "head_sha": pr_record.head_sha,
        "pr_id": pr_record.id,
        "delivery_id": delivery_id,
        "analysis": analysis_data,
        "analysis_error": analysis_error,
    }
