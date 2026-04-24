from __future__ import annotations

from typing import Any
from uuid import uuid4


def _is_present(value: str | None) -> bool:
    return bool(value and value.strip())


def normalize_connected_user_status(status: str | None) -> str:
    return status.lower() if status else "draft"


def is_connected_user_active(status: str | None) -> bool:
    normalized = normalize_connected_user_status(status)
    return normalized in {"activated", "active"}


def format_connected_user_status(status: str | None) -> str:
    normalized = normalize_connected_user_status(status)
    if normalized in {"activated", "active"}:
        return "Active"
    if normalized == "input_required":
        return "Required Information"
    return normalized.replace("_", " ").title()


def to_xflow_business_type(value: str | None) -> str:
    if value == "individual":
        return "individual"
    if value == "partnership":
        return "partnership"
    if value == "llp":
        return "limited_liability_partnership"
    if value == "sole_proprietorship":
        return "sole_proprietor"
    return "company"


def build_connected_user_nickname(payload: dict[str, Any]) -> str:
    existing_nickname = payload.get("existingNickname")
    if _is_present(existing_nickname):
        return existing_nickname.strip()

    base = (payload.get("dba") or payload.get("legalName") or "connected-user").lower()
    base = "-".join(filter(None, "".join(ch if ch.isalnum() else "-" for ch in base).split("-")))[:24]
    suffix_seed = (payload.get("accountId") or str(uuid4())).replace("-", "")
    suffix = suffix_seed[-6:].lower()
    return f"{base or 'connected-user'}-{suffix}" if suffix else (base or "connected-user")


def validate_company_personnel_requirement(
    account: dict[str, Any],
    persons: list[dict[str, Any]],
) -> dict[str, Any]:
    business_type = ((account.get("business_details") or {}).get("type") or "").lower()
    if business_type != "company":
        return {"valid": True, "error": None}

    coverage = {
        "director": any(bool((person.get("relationship") or {}).get("director")) for person in persons),
        "owner": any(bool((person.get("relationship") or {}).get("owner")) for person in persons),
        "representative": any(bool((person.get("relationship") or {}).get("representative")) for person in persons),
    }
    missing = [role for role, satisfied in coverage.items() if not satisfied]
    if missing:
        return {
            "valid": False,
            "error": "Company accounts must have at least one director, owner, and representative before activation. Missing: "
            + ", ".join(missing)
            + ".",
        }

    return {"valid": True, "error": None}


def build_connected_user_snapshot(
    account: dict[str, Any],
    payout_addresses: list[dict[str, Any]],
    persons: list[dict[str, Any]],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    business = account.get("business_details") or {}
    address = business.get("physical_address") or {}
    ids = business.get("ids") or {}
    monthly_volume = (business.get("estimated_monthly_volume") or {}).get("amount")
    purpose_codes = account.get("purpose_code") or []
    director_count = sum(1 for person in persons if (person.get("relationship") or {}).get("director"))

    requirements = [
        {"field": "nickname", "label": "Nickname", "section": "basic_information", "satisfied": _is_present(account.get("nickname"))},
        {
            "field": "business_details.dba",
            "label": "Business display name",
            "section": "basic_information",
            "satisfied": _is_present(business.get("dba")),
        },
        {
            "field": "business_details.legal_name",
            "label": "Legal name",
            "section": "basic_information",
            "satisfied": _is_present(business.get("legal_name")),
        },
        {
            "field": "business_details.email",
            "label": "Business email",
            "section": "basic_information",
            "satisfied": _is_present(business.get("email")),
        },
        {
            "field": "business_details.type",
            "label": "Business type",
            "section": "basic_information",
            "satisfied": _is_present(business.get("type")),
        },
        {
            "field": "business_details.date_of_incorporation",
            "label": "Date of incorporation",
            "section": "about_business",
            "satisfied": _is_present(business.get("date_of_incorporation")),
        },
        {
            "field": "business_details.website",
            "label": "Website",
            "section": "about_business",
            "satisfied": _is_present(business.get("website")),
        },
        {
            "field": "business_details.product_category",
            "label": "Product category",
            "section": "about_business",
            "satisfied": _is_present(business.get("product_category")),
        },
        {
            "field": "business_details.product_description",
            "label": "Product description",
            "section": "about_business",
            "satisfied": _is_present(business.get("product_description")),
        },
        {
            "field": "business_details.physical_address.line1",
            "label": "Registered address line 1",
            "section": "about_business",
            "satisfied": _is_present(address.get("line1")),
        },
        {
            "field": "business_details.physical_address.city",
            "label": "Registered city",
            "section": "about_business",
            "satisfied": _is_present(address.get("city")),
        },
        {
            "field": "business_details.physical_address.state",
            "label": "Registered state",
            "section": "about_business",
            "satisfied": _is_present(address.get("state")),
        },
        {
            "field": "business_details.physical_address.postal_code",
            "label": "Registered postal code",
            "section": "about_business",
            "satisfied": _is_present(address.get("postal_code")),
        },
        {
            "field": "business_details.physical_address.country",
            "label": "Registered country",
            "section": "about_business",
            "satisfied": _is_present(address.get("country")),
        },
        {
            "field": "business_details.ids.business",
            "label": "Business registration id",
            "section": "business_identifiers",
            "satisfied": _is_present(ids.get("business")),
        },
        {
            "field": "business_details.ids.tax",
            "label": "PAN / tax id",
            "section": "business_identifiers",
            "satisfied": _is_present(ids.get("tax")),
        },
        {
            "field": "business_details.ids.tax_gst",
            "label": "GST number",
            "section": "business_identifiers",
            "satisfied": _is_present(ids.get("tax_gst")),
        },
        {
            "field": "persons.director.1",
            "label": "Primary director",
            "section": "personnel_information",
            "satisfied": director_count >= 1,
        },
        {
            "field": "persons.director.2",
            "label": "Secondary director",
            "section": "personnel_information",
            "satisfied": director_count >= 2,
        },
        {
            "field": "address.user_payout",
            "label": "Payout bank account",
            "section": "bank_details",
            "satisfied": len(payout_addresses) > 0,
        },
        {
            "field": "business_details.merchant_category_code",
            "label": "Merchant category code",
            "section": "fees",
            "satisfied": _is_present(business.get("merchant_category_code")),
        },
        {
            "field": "business_details.merchant_size",
            "label": "Merchant size",
            "section": "fees",
            "satisfied": _is_present(business.get("merchant_size")),
        },
        {
            "field": "business_details.estimated_monthly_volume.amount",
            "label": "Estimated monthly volume",
            "section": "fees",
            "satisfied": _is_present(monthly_volume),
        },
        {
            "field": "purpose_code",
            "label": "Purpose code",
            "section": "fees",
            "satisfied": len(purpose_codes) > 0,
        },
        {
            "field": "tos_acceptance",
            "label": "Terms of service acceptance",
            "section": "summary_and_declaration",
            "satisfied": bool((account.get("tos_acceptance") or {}).get("time")),
        },
    ]

    if business.get("type") == "company":
        validation = validate_company_personnel_requirement(account, persons)
        missing_roles = []
        if not validation["valid"]:
            message = validation["error"] or ""
            missing_roles = [role.strip().rstrip(".") for role in message.split("Missing:")[-1].split(",")] if "Missing:" in message else []
        requirements.extend(
            [
                {
                    "field": "persons.owner",
                    "label": "Account owner",
                    "section": "personnel_information",
                    "satisfied": "owner" not in missing_roles,
                },
                {
                    "field": "persons.representative",
                    "label": "Business representative",
                    "section": "personnel_information",
                    "satisfied": "representative" not in missing_roles,
                },
            ]
        )

    required_items = [
        {
            "field": item["field"],
            "label": item["label"],
            "section": item["section"],
        }
        for item in requirements
        if not item["satisfied"]
    ]

    total = len(requirements)
    completed = max(total - len(required_items), 0)
    return {
        "account": account,
        "balance": (options or {}).get("balance"),
        "payoutAddresses": payout_addresses,
        "persons": persons,
        "progress": {
            "completed": completed,
            "percent": round((completed / total) * 100) if total else 0,
            "total": total,
        },
        "recentTopups": (options or {}).get("recentTopups", []),
        "requiredItems": required_items,
        "statusLabel": format_connected_user_status(account.get("status")),
        "topUpSourceAccountId": (options or {}).get("topUpSourceAccountId"),
        "treasuryWarning": (options or {}).get("treasuryWarning"),
        "transactionsEnabled": is_connected_user_active(account.get("status")),
    }
