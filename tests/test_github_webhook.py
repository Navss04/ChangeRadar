"""Unit and integration tests for Phase 19.3: GitHub Webhook Integration with HMAC-SHA256 Verification.

Covers:
- HMAC-SHA256 constant-time signature verification.
- Rejection of invalid, missing, or malformed signatures.
- Missing GITHUB_WEBHOOK_SECRET error handling.
- Idempotency with X-GitHub-Delivery duplicate tracking.
- Webhook events: ping, pull_request (opened, synchronize, reopened, closed, merged).
- Detection of head SHA changes on 'synchronize' event.
- Malformed JSON and payload structure validation.
- Repository resolution and strict multi-tenant repository isolation.
"""

import asyncio
import hashlib
import hmac
import json
import uuid
from typing import Any, Dict, Optional

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

from app.api.v1.endpoints.github import (
    github_webhook_endpoint,
    process_github_webhook_request,
)
from app.core.exceptions import (
    RepositoryNotFoundError,
    WebhookConfigurationError,
    WebhookPayloadError,
    WebhookSignatureVerificationError,
)
from app.database import Base
from app.models.pull_request import PullRequest
from app.models.repository import Repository
from app.services.github_webhook_service import (
    WebhookDeliveryTracker,
    delivery_tracker,
    find_repository_for_webhook,
    handle_github_webhook,
    verify_webhook_signature,
)


TEST_WEBHOOK_SECRET = "test_super_secret_webhook_key_2026"


def generate_signature(body: bytes, secret: str = TEST_WEBHOOK_SECRET) -> str:
    """Compute GitHub's standard X-Hub-Signature-256 header value."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_starlette_request(
    body: bytes,
    headers: Dict[str, str],
) -> Request:
    """Construct a mock Starlette Request with pre-buffered body."""
    header_tuples = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in headers.items()
    ]
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/github/webhook",
        "headers": header_tuples,
    }
    req = Request(scope)
    req._body = body
    return req


@pytest.fixture
def db_session():
    """In-memory SQLite database session fixture."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def sample_repo(db_session):
    """Fixture providing a registered Repository in the database."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="changeradar",
        owner="octocat",
        url="https://github.com/octocat/changeradar",
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


@pytest.fixture
def second_repo(db_session):
    """Fixture providing an isolated second repository."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="otherproject",
        owner="otherorg",
        url="https://github.com/otherorg/otherproject",
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


@pytest.fixture(autouse=True)
def clean_delivery_tracker():
    """Reset global delivery tracker before each test."""
    delivery_tracker.reset()
    yield
    delivery_tracker.reset()


# --- 1. Signature Verification Tests ---


def test_verify_webhook_signature_valid():
    body = b'{"action": "opened"}'
    sig = generate_signature(body, TEST_WEBHOOK_SECRET)
    assert verify_webhook_signature(body, sig, secret=TEST_WEBHOOK_SECRET) is True


def test_verify_webhook_signature_invalid():
    body = b'{"action": "opened"}'
    bad_sig = "sha256=0000000000000000000000000000000000000000000000000000000000000000"
    with pytest.raises(WebhookSignatureVerificationError, match="Invalid HMAC-SHA256 signature"):
        verify_webhook_signature(body, bad_sig, secret=TEST_WEBHOOK_SECRET)


def test_verify_webhook_signature_missing_header():
    body = b'{"action": "opened"}'
    with pytest.raises(WebhookSignatureVerificationError, match="Missing required"):
        verify_webhook_signature(body, None, secret=TEST_WEBHOOK_SECRET)

    with pytest.raises(WebhookSignatureVerificationError, match="Missing required"):
        verify_webhook_signature(body, "", secret=TEST_WEBHOOK_SECRET)


def test_verify_webhook_signature_malformed_header():
    body = b'{"action": "opened"}'
    # Missing sha256= prefix
    with pytest.raises(WebhookSignatureVerificationError, match="Expected 'sha256="):
        verify_webhook_signature(body, "invalid_prefix_hex_value", secret=TEST_WEBHOOK_SECRET)


def test_verify_webhook_signature_unconfigured_secret(monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", "")
    with pytest.raises(WebhookConfigurationError, match="not configured"):
        verify_webhook_signature(b"{}", "sha256=abc", secret=None)


# --- 2. Delivery Tracker / Idempotency Tests ---


def test_delivery_tracker_idempotency():
    tracker = WebhookDeliveryTracker(max_entries=3)
    deliv_id = "delivery-uuid-12345"

    assert tracker.is_duplicate(deliv_id) is False
    tracker.record_delivery(deliv_id)
    assert tracker.is_duplicate(deliv_id) is True

    # None or empty delivery_id is safe
    assert tracker.is_duplicate(None) is False
    tracker.record_delivery(None)


def test_delivery_tracker_bounded_eviction():
    tracker = WebhookDeliveryTracker(max_entries=2)
    tracker.record_delivery("deliv-1")
    tracker.record_delivery("deliv-2")
    assert tracker.is_duplicate("deliv-1") is True
    assert tracker.is_duplicate("deliv-2") is True

    # Exceed capacity
    tracker.record_delivery("deliv-3")
    assert tracker.is_duplicate("deliv-1") is False  # Evicted oldest
    assert tracker.is_duplicate("deliv-2") is True
    assert tracker.is_duplicate("deliv-3") is True


# --- 3. Repository Matching & Isolation Tests ---


def test_find_repository_for_webhook_by_owner_and_name(db_session, sample_repo):
    payload_repo = {"name": "changeradar", "owner": {"login": "octocat"}}
    matched = find_repository_for_webhook(payload_repo, db_session)
    assert matched is not None
    assert matched.id == sample_repo.id


def test_find_repository_for_webhook_by_full_name_and_url(db_session, sample_repo):
    payload_repo = {
        "name": "changeradar",
        "full_name": "octocat/changeradar",
        "html_url": "https://github.com/octocat/changeradar",
    }
    matched = find_repository_for_webhook(payload_repo, db_session)
    assert matched is not None
    assert matched.id == sample_repo.id


def test_find_repository_for_webhook_unregistered(db_session, sample_repo):
    payload_repo = {"name": "unknown_repo", "owner": {"login": "someone_else"}}
    matched = find_repository_for_webhook(payload_repo, db_session)
    assert matched is None


# --- 4. Webhook Event Handling Logic Tests ---


def test_handle_webhook_ping_event(db_session):
    res = handle_github_webhook("ping", "deliv-ping", {"zen": "Keep it logically awesome."}, db_session)
    assert res["status"] == "ok"
    assert res["event"] == "ping"
    assert res["message"] == "pong"
    assert delivery_tracker.is_duplicate("deliv-ping") is True


def test_handle_webhook_ignored_event(db_session):
    res = handle_github_webhook("push", "deliv-push", {"ref": "refs/heads/main"}, db_session)
    assert res["status"] == "ignored"
    assert res["event"] == "push"


def test_handle_webhook_pr_opened(db_session, sample_repo):
    payload = {
        "action": "opened",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "id": 1001,
            "number": 42,
            "title": "feat: deterministic blast radius",
            "body": "Improves test speed",
            "state": "open",
            "merged": False,
            "merged_at": None,
            "user": {"login": "alice"},
            "base": {"ref": "main", "sha": "base_commit_111"},
            "head": {"ref": "feature/blast", "sha": "head_commit_222"},
            "html_url": "https://github.com/octocat/changeradar/pull/42",
            "draft": False,
            "created_at": "2026-11-17T12:00:00Z",
            "updated_at": "2026-11-17T12:00:00Z",
        },
    }

    result = handle_github_webhook("pull_request", "deliv-pr-42", payload, db_session)
    assert result["status"] == "processed"
    assert result["action"] == "opened"
    assert result["pr_number"] == 42
    assert result["state"] == "open"
    assert result["head_sha"] == "head_commit_222"

    # Confirm record created in DB
    pr = db_session.query(PullRequest).filter(PullRequest.pr_number == 42).first()
    assert pr is not None
    assert pr.repository_id == sample_repo.id
    assert pr.author == "alice"
    assert pr.head_sha == "head_commit_222"


def test_handle_webhook_pr_synchronize_updated_head(db_session, sample_repo):
    # Step 1: Open PR
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=50,
        title="Sync test",
        base_branch="main",
        base_sha="base_1",
        head_branch="feature",
        head_sha="head_v1",
        state="open",
    )
    db_session.add(pr)
    db_session.commit()

    # Step 2: Receive 'synchronize' event with updated head SHA
    payload = {
        "action": "synchronize",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "number": 50,
            "title": "Sync test",
            "state": "open",
            "user": {"login": "bob"},
            "base": {"ref": "main", "sha": "base_1"},
            "head": {"ref": "feature", "sha": "head_v2_pushed"},
            "merged": False,
        },
    }

    result = handle_github_webhook("pull_request", "deliv-sync-50", payload, db_session)
    assert result["status"] == "processed"
    assert result["action"] == "synchronize"
    assert result["head_sha_changed"] is True
    assert result["head_sha"] == "head_v2_pushed"

    # Verify DB update
    updated_pr = db_session.query(PullRequest).filter(PullRequest.pr_number == 50).first()
    assert updated_pr.head_sha == "head_v2_pushed"


def test_handle_webhook_pr_reopened(db_session, sample_repo):
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=60,
        title="Reopened PR",
        base_branch="main",
        base_sha="base_sha",
        head_branch="feature",
        head_sha="head_sha",
        state="closed",
    )
    db_session.add(pr)
    db_session.commit()

    payload = {
        "action": "reopened",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "number": 60,
            "title": "Reopened PR",
            "state": "open",
            "base": {"ref": "main", "sha": "base_sha"},
            "head": {"ref": "feature", "sha": "head_sha"},
        },
    }

    result = handle_github_webhook("pull_request", "deliv-reopen", payload, db_session)
    assert result["status"] == "processed"
    assert result["state"] == "open"

    db_session.refresh(pr)
    assert pr.state == "open"


def test_handle_webhook_pr_closed_unmerged(db_session, sample_repo):
    payload = {
        "action": "closed",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "number": 70,
            "title": "Rejected PR",
            "state": "closed",
            "merged": False,
            "merged_at": None,
            "base": {"ref": "main", "sha": "base_sha"},
            "head": {"ref": "rejected", "sha": "head_sha"},
        },
    }

    result = handle_github_webhook("pull_request", "deliv-closed-unmerged", payload, db_session)
    assert result["status"] == "processed"
    assert result["state"] == "closed"


def test_handle_webhook_pr_closed_merged(db_session, sample_repo):
    payload = {
        "action": "closed",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "number": 80,
            "title": "Merged PR",
            "state": "closed",
            "merged": True,
            "merged_at": "2026-11-17T12:30:00Z",
            "base": {"ref": "main", "sha": "base_sha"},
            "head": {"ref": "feature", "sha": "head_sha"},
        },
    }

    result = handle_github_webhook("pull_request", "deliv-closed-merged", payload, db_session)
    assert result["status"] == "processed"
    assert result["state"] == "merged"

    pr = db_session.query(PullRequest).filter(PullRequest.pr_number == 80).first()
    assert pr.state == "merged"
    assert pr.merged_at is not None


def test_handle_webhook_unregistered_repo_raises(db_session):
    payload = {
        "action": "opened",
        "repository": {"name": "untracked_repo", "owner": {"login": "stranger"}},
        "pull_request": {
            "number": 1,
            "base": {"ref": "main", "sha": "b"},
            "head": {"ref": "h", "sha": "h"},
        },
    }

    with pytest.raises(RepositoryNotFoundError, match="not registered"):
        handle_github_webhook("pull_request", "deliv-err", payload, db_session)


def test_handle_webhook_invalid_payload_raises(db_session):
    # Missing action
    with pytest.raises(WebhookPayloadError, match="action"):
        handle_github_webhook("pull_request", "deliv-x", {"pull_request": {}, "repository": {}}, db_session)

    # Missing pull_request object
    with pytest.raises(WebhookPayloadError, match="pull_request"):
        handle_github_webhook("pull_request", "deliv-y", {"action": "opened", "repository": {}}, db_session)


# --- 5. Full Webhook Endpoint Processing Tests ---


def test_endpoint_valid_pr_opened(db_session, sample_repo, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)

    payload_dict = {
        "action": "opened",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "number": 99,
            "title": "End-to-end webhook test",
            "user": {"login": "octocat"},
            "base": {"ref": "main", "sha": "b_99"},
            "head": {"ref": "feat-99", "sha": "h_99"},
            "state": "open",
        },
    }
    raw_body = json.dumps(payload_dict).encode("utf-8")
    sig = generate_signature(raw_body, TEST_WEBHOOK_SECRET)

    headers = {
        "x-hub-signature-256": sig,
        "x-github-event": "pull_request",
        "x-github-delivery": "deliv-e2e-99",
        "content-type": "application/json",
    }

    response = process_github_webhook_request(raw_body=raw_body, headers=headers, db=db_session)
    assert response["status"] == "processed"
    assert response["pr_number"] == 99
    assert response["head_sha"] == "h_99"


def test_endpoint_duplicate_delivery_idempotent(db_session, sample_repo, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)

    payload_dict = {
        "action": "opened",
        "repository": {"name": "changeradar", "owner": {"login": "octocat"}},
        "pull_request": {
            "number": 100,
            "title": "Idempotency test",
            "base": {"ref": "main", "sha": "b_100"},
            "head": {"ref": "feat-100", "sha": "h_100"},
        },
    }
    raw_body = json.dumps(payload_dict).encode("utf-8")
    sig = generate_signature(raw_body, TEST_WEBHOOK_SECRET)
    deliv_id = "deliv-duplicate-check-100"

    headers = {
        "x-hub-signature-256": sig,
        "x-github-event": "pull_request",
        "x-github-delivery": deliv_id,
    }

    res1 = process_github_webhook_request(raw_body=raw_body, headers=headers, db=db_session)
    assert res1["status"] == "processed"

    # Second delivery with identical X-GitHub-Delivery ID
    res2 = process_github_webhook_request(raw_body=raw_body, headers=headers, db=db_session)
    assert res2["status"] == "duplicate"
    assert res2["delivery_id"] == deliv_id


def test_endpoint_rejects_missing_signature(db_session, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)

    with pytest.raises(HTTPException) as exc:
        process_github_webhook_request(
            raw_body=b'{"action":"opened"}',
            headers={"x-github-event": "pull_request"},
            db=db_session,
        )
    assert exc.value.status_code == 401


def test_endpoint_rejects_invalid_signature(db_session, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)

    with pytest.raises(HTTPException) as exc:
        process_github_webhook_request(
            raw_body=b'{"action":"opened"}',
            headers={"x-hub-signature-256": "sha256=invalid_hash", "x-github-event": "pull_request"},
            db=db_session,
        )
    assert exc.value.status_code == 401


def test_endpoint_missing_secret_returns_500(db_session, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", "")

    with pytest.raises(HTTPException) as exc:
        process_github_webhook_request(
            raw_body=b'{}',
            headers={"x-hub-signature-256": "sha256=abc", "x-github-event": "ping"},
            db=db_session,
        )
    assert exc.value.status_code == 500


def test_endpoint_malformed_json_returns_400(db_session, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)
    raw_body = b"not_valid_json"
    sig = generate_signature(raw_body, TEST_WEBHOOK_SECRET)

    with pytest.raises(HTTPException) as exc:
        process_github_webhook_request(
            raw_body=raw_body,
            headers={"x-hub-signature-256": sig, "x-github-event": "pull_request"},
            db=db_session,
        )
    assert exc.value.status_code == 400


def test_endpoint_unregistered_repo_returns_404(db_session, monkeypatch):
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)
    payload = {
        "action": "opened",
        "repository": {"name": "ghost_repo", "owner": {"login": "ghost_user"}},
        "pull_request": {"number": 1, "base": {"ref": "main"}, "head": {"ref": "patch"}},
    }
    raw_body = json.dumps(payload).encode("utf-8")
    sig = generate_signature(raw_body, TEST_WEBHOOK_SECRET)

    with pytest.raises(HTTPException) as exc:
        process_github_webhook_request(
            raw_body=raw_body,
            headers={"x-hub-signature-256": sig, "x-github-event": "pull_request"},
            db=db_session,
        )
    assert exc.value.status_code == 404
