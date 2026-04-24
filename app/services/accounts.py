from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.services.xflow_client import XflowApiError, XflowClient


def _normalize(value: str | None) -> str:
    return value.strip().lower() if value else ""


def _account_matches_parent(account: dict[str, Any], parent_account_id: str | None) -> bool:
    if not parent_account_id:
        return True
    return account.get("id") == parent_account_id or account.get("parent_account_id") == parent_account_id


def _is_reusable_status(status: str | None) -> bool:
    return _normalize(status) in {"draft", "input_required", "verifying", "activated", "active"}


def _status_priority(status: str | None) -> int:
    normalized = _normalize(status)
    if normalized in {"activated", "active"}:
        return 4
    if normalized == "verifying":
        return 3
    if normalized == "input_required":
        return 2
    if normalized == "draft":
        return 1
    return 0


def _matches_reusable_identity(account: dict[str, Any], lookup: dict[str, Any]) -> bool:
    business = account.get("business_details") or {}
    if account.get("type") != "user" or not _is_reusable_status(account.get("status")):
        return False
    if _normalize(business.get("email")) != _normalize(lookup.get("email")):
        return False
    if _normalize(business.get("legal_name")) != _normalize(lookup.get("legalName")):
        return False

    business_type = lookup.get("businessType")
    if business_type and _normalize(business.get("type")) != _normalize(business_type):
        return False

    return True


def _choose_preferred_account(
    current: dict[str, Any] | None,
    candidate: dict[str, Any],
    lookup: dict[str, Any],
) -> dict[str, Any]:
    if current is None:
        return candidate

    current_priority = _status_priority(current.get("status"))
    candidate_priority = _status_priority(candidate.get("status"))
    if candidate_priority != current_priority:
        return candidate if candidate_priority > current_priority else current

    current_dba_match = _normalize((current.get("business_details") or {}).get("dba")) == _normalize(lookup.get("dba"))
    candidate_dba_match = _normalize((candidate.get("business_details") or {}).get("dba")) == _normalize(lookup.get("dba"))
    if candidate_dba_match != current_dba_match:
        return candidate if candidate_dba_match else current

    return candidate if (candidate.get("created") or 0) > (current.get("created") or 0) else current


def find_reusable_connected_user_account(
    client: XflowClient,
    settings: Settings,
    lookup: dict[str, Any],
) -> dict[str, Any] | None:
    parent_account_id = settings.resolved_parent_account_id
    starting_after: str | None = None
    best_match: dict[str, Any] | None = None

    for _ in range(20):
        response = client.request_json(
            "accounts",
            query={
                "limit": 10,
                "starting_after": starting_after,
            },
        )
        data = response.get("data", []) if isinstance(response, dict) else []

        for account in data:
            if _account_matches_parent(account, parent_account_id) and _matches_reusable_identity(account, lookup):
                best_match = _choose_preferred_account(best_match, account, lookup)

        if not response.get("has_next") or not data:
            return best_match

        starting_after = data[-1].get("id")

    return best_match


def _find_account_from_platform_list(
    client: XflowClient,
    settings: Settings,
    account_id: str,
) -> dict[str, Any] | None:
    parent_account_id = settings.resolved_parent_account_id
    starting_after: str | None = None

    for _ in range(10):
        response = client.request_json(
            "accounts",
            query={
                "limit": 10,
                "starting_after": starting_after,
            },
        )
        data = response.get("data", []) if isinstance(response, dict) else []

        for account in data:
            if account.get("id") == account_id and _account_matches_parent(account, parent_account_id):
                return account

        if not response.get("has_next") or not data:
            return None

        starting_after = data[-1].get("id")

    return None


def get_xflow_account(client: XflowClient, settings: Settings, account_id: str) -> dict[str, Any]:
    try:
        response = client.request_json(f"accounts/{account_id}")
        return response if isinstance(response, dict) else {}
    except XflowApiError as exc:
        first_error = (exc.details or {}).get("errors", [{}])[0] if exc.details else {}
        code = first_error.get("code") if isinstance(first_error, dict) else None
        if exc.status == 404 and code == "object_not_found":
            fallback = _find_account_from_platform_list(client, settings, account_id)
            if fallback:
                return fallback
        raise
