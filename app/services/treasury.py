from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.services.xflow_client import XflowClient


def get_connected_user_treasury_snapshot(
    client: XflowClient,
    settings: Settings,
    account_id: str,
) -> dict[str, Any]:
    top_up_source_account_id = settings.resolved_parent_account_id

    try:
        balance = client.request_json(
            "balance",
            headers={"Xflow-Account": account_id},
        )
        recent_topups_response = client.request_json(
            "transfers",
            headers={"Xflow-Account": account_id},
            query={
                "limit": 5,
                "to.account_id": account_id,
                "type": "platform_debit",
            },
        )
        recent_topups = recent_topups_response.get("data", []) if isinstance(recent_topups_response, dict) else []

        return {
            "balance": balance,
            "recentTopups": recent_topups,
            "topUpSourceAccountId": top_up_source_account_id,
            "treasuryWarning": None,
        }
    except Exception as exc:
        return {
            "balance": None,
            "recentTopups": [],
            "topUpSourceAccountId": top_up_source_account_id,
            "treasuryWarning": str(exc),
        }


def create_connected_user_topup(
    client: XflowClient,
    settings: Settings,
    account_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    top_up_source_account_id = settings.resolved_parent_account_id
    if not top_up_source_account_id:
        raise RuntimeError(
            "Set XFLOW_PARENT_ACCOUNT_ID or XFLOW_PLATFORM_ACCOUNT_ID before topping up a connected user."
        )
    if top_up_source_account_id == account_id:
        raise RuntimeError("The platform source account and connected user account cannot be the same.")

    response = client.request_json(
        "transfers",
        method="POST",
        headers={"Xflow-Account": account_id},
        body={
            **({"description": payload["description"]} if payload.get("description") else {}),
            **({"metadata": payload["metadata"]} if payload.get("metadata") else {}),
            "from": {
                "account_id": top_up_source_account_id,
                "amount": payload["amount"],
                "currency": payload["currency"],
            },
            "to": {
                "account_id": account_id,
                "currency": payload["currency"],
            },
            "type": "platform_debit",
        },
    )
    return response if isinstance(response, dict) else {}
