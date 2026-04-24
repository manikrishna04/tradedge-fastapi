from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from app.constants.purpose_codes import XFLOW_EXPORT_PURPOSE_CODES
from app.core.config import Settings, get_settings
from app.schemas.xflow import (
    CreatePartnerAccountPayload,
    CreatePartnerPayload,
    CreatePayoutAddressPayload,
    CreatePayoutPayload,
    CreateReceivablePayload,
    ExporterAccountPayload,
    MultiStepOnboardingPayload,
    PreviewReceivableReconciliationPayload,
    ReceivableQuoteLockPayload,
    ReceivableQuotePayload,
    ReconcileReceivablePayload,
    SimulatePaymentPayload,
    StatusRequestPayload,
    TopupPayload,
    UpdateConnectedUserPayload,
)
from app.services.accounts import find_reusable_connected_user_account, get_xflow_account
from app.services.invoices import derive_buyer_email
from app.services.onboarding import (
    build_connected_user_nickname,
    build_connected_user_snapshot,
    format_connected_user_status,
    is_connected_user_active,
    normalize_connected_user_status,
    to_xflow_business_type,
    validate_company_personnel_requirement,
)
from app.services.treasury import create_connected_user_topup, get_connected_user_treasury_snapshot
from app.services.xflow_client import XflowClient

router = APIRouter(tags=["xflow"])


def get_xflow_client(settings: Settings = Depends(get_settings)) -> XflowClient:
    return XflowClient(settings)


def _list_xflow_objects(
    client: XflowClient,
    path: str,
    account_id: str,
    query: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    response = client.request_json(path, headers={"Xflow-Account": account_id}, query=query)
    if isinstance(response, dict):
        return response.get("data", [])
    return []


def _get_request_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip") or "127.0.0.1"
    return forwarded.split(",")[0].strip() or "127.0.0.1"


def _can_edit_connected_user_account(status: str | None) -> bool:
    return normalize_connected_user_status(status) in {"draft", "input_required"}


def _normalize(value: str | None) -> str:
    return value.strip().lower() if value else ""


def _build_person_payload(
    person: dict[str, str],
    *,
    business_type: str,
    is_primary_director: bool,
) -> dict[str, Any]:
    is_company_type = business_type == "company"
    relationship = {
        "director": True,
        **({"representative": True} if is_primary_director else {}),
        **({"owner": True} if is_company_type and is_primary_director else {}),
    }
    return {
        "full_name": person["fullName"],
        "relationship": relationship,
        "supporting_ids": {"tax": person["pan"]},
    }


def _is_updatable_person(person: dict[str, Any]) -> bool:
    return _normalize(person.get("status")) == "unverified"


def _person_matches_identity(existing_person: dict[str, Any], desired_person: dict[str, Any]) -> bool:
    return _normalize(existing_person.get("full_name")) == _normalize(desired_person.get("full_name")) and _normalize(
        (existing_person.get("supporting_ids") or {}).get("tax")
    ) == _normalize((desired_person.get("supporting_ids") or {}).get("tax"))


def _person_matches_relationships(existing_person: dict[str, Any], desired_person: dict[str, Any]) -> bool:
    existing_relationship = existing_person.get("relationship") or {}
    desired_relationship = desired_person.get("relationship") or {}
    return (
        bool(existing_relationship.get("director")) == bool(desired_relationship.get("director"))
        and bool(existing_relationship.get("owner")) == bool(desired_relationship.get("owner"))
        and bool(existing_relationship.get("representative")) == bool(desired_relationship.get("representative"))
    )


def _find_existing_person(
    desired_person: dict[str, Any],
    existing_people: list[dict[str, Any]],
    used_person_ids: set[str],
) -> dict[str, Any] | None:
    available_people = [person for person in existing_people if person.get("id") not in used_person_ids]
    desired_tax = _normalize((desired_person.get("supporting_ids") or {}).get("tax"))
    desired_name = _normalize(desired_person.get("full_name"))

    if desired_tax:
        for person in available_people:
            if _normalize((person.get("supporting_ids") or {}).get("tax")) == desired_tax:
                return person

    if desired_name:
        for person in available_people:
            if _normalize(person.get("full_name")) == desired_name:
                return person

    if (desired_person.get("relationship") or {}).get("representative"):
        for person in available_people:
            relationship = person.get("relationship") or {}
            if relationship.get("representative") or relationship.get("owner"):
                return person
        return None

    for person in available_people:
        relationship = person.get("relationship") or {}
        if relationship.get("director") and not relationship.get("representative"):
            return person

    return None


def _refetch_receivable(client: XflowClient, exporter_account_id: str, receivable_id: str, attempts: int = 4) -> dict[str, Any]:
    receivable = client.request_json(
        f"receivables/{receivable_id}",
        headers={"Xflow-Account": exporter_account_id},
    )
    remaining_attempts = attempts

    while remaining_attempts > 0 and _normalize((receivable or {}).get("status")) == "draft":
        time.sleep(0.8)
        receivable = client.request_json(
            f"receivables/{receivable_id}",
            headers={"Xflow-Account": exporter_account_id},
        )
        remaining_attempts -= 1

    return receivable if isinstance(receivable, dict) else {}


@router.get("/purpose-codes")
def get_purpose_codes() -> dict[str, Any]:
    return {"purposeCodes": XFLOW_EXPORT_PURPOSE_CODES}


@router.get("/account/{account_id}")
def get_account_snapshot(
    account_id: str,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    account = get_xflow_account(client, settings, account_id)
    payout_addresses = _list_xflow_objects(
        client,
        "addresses",
        account_id,
        {"category": "user_payout", "linked_id": account_id},
    )
    persons = _list_xflow_objects(client, "persons", account_id)
    treasury_snapshot = get_connected_user_treasury_snapshot(client, settings, account_id)

    return build_connected_user_snapshot(
        account,
        payout_addresses,
        persons,
        treasury_snapshot,
    )


@router.post("/create-account")
def create_account(
    payload: ExporterAccountPayload,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    reusable_account = find_reusable_connected_user_account(
        client,
        settings,
        {
            "businessType": to_xflow_business_type(payload.businessType),
            "dba": payload.dba,
            "email": payload.email,
            "legalName": payload.legalName,
        },
    )

    account = reusable_account or client.request_json(
        "accounts",
        method="POST",
        body={
            "nickname": payload.nickname
            or build_connected_user_nickname(
                {
                    "dba": payload.dba,
                    "legalName": payload.legalName,
                }
            ),
            "type": "user",
            "business_details": {
                **({"dba": payload.dba} if payload.dba else {}),
                "email": payload.email,
                "legal_name": payload.legalName,
                "physical_address": {
                    "country": payload.countryCode,
                },
                "type": to_xflow_business_type(payload.businessType),
            },
        },
    )

    return {"account": account}


@router.post("/account/{account_id}/update")
def update_account(
    account_id: str,
    payload: UpdateConnectedUserPayload,
    request: Request,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    current_account = get_xflow_account(client, settings, account_id)
    next_business_details = {
        **(current_account.get("business_details") or {}),
        **(
            {
                "date_of_incorporation": payload.businessDetails.dateOfIncorporation,
                "dba": payload.businessDetails.dba,
                "email": payload.businessDetails.email,
                "estimated_monthly_volume": {
                    "amount": payload.businessDetails.estimatedMonthlyVolume,
                    "currency": "USD",
                }
                if payload.businessDetails.estimatedMonthlyVolume
                else (current_account.get("business_details") or {}).get("estimated_monthly_volume"),
                "legal_name": payload.businessDetails.legalName,
                "merchant_category_code": payload.businessDetails.merchantCategoryCode
                or (current_account.get("business_details") or {}).get("merchant_category_code"),
                "merchant_size": payload.businessDetails.merchantSize
                or (current_account.get("business_details") or {}).get("merchant_size"),
                "product_category": payload.businessDetails.productCategory,
                "product_description": payload.businessDetails.productDescription,
                "type": to_xflow_business_type(payload.businessDetails.businessType)
                if payload.businessDetails.businessType
                else (current_account.get("business_details") or {}).get("type"),
                "website": str(payload.businessDetails.website),
            }
            if payload.businessDetails
            else {}
        ),
        **(
            {
                "physical_address": {
                    **((current_account.get("business_details") or {}).get("physical_address") or {}),
                    "city": payload.address.city,
                    "country": payload.address.country,
                    "line1": payload.address.line1,
                    "postal_code": payload.address.postalCode,
                    "state": payload.address.state,
                }
            }
            if payload.address
            else {}
        ),
        **(
            {
                "ids": {
                    **((current_account.get("business_details") or {}).get("ids") or {}),
                    "business": payload.tax.businessId,
                    "tax": payload.tax.pan,
                    "tax_gst": payload.tax.gst,
                }
            }
            if payload.tax
            else {}
        ),
    }

    body = {
        "business_details": next_business_details,
        **({"nickname": payload.nickname} if payload.nickname else {}),
        **({"purpose_code": [{"code": code} for code in payload.purposeCodes]} if payload.purposeCodes else {}),
        **(
            {
                "tos_acceptance": {
                    "ip": _get_request_ip(request),
                    "time": int(time.time()),
                    "user_agent": request.headers.get("user-agent") or "TradEdge Sandbox",
                }
            }
            if payload.tosAccepted
            else {}
        ),
    }

    client.request_json(
        f"accounts/{account_id}",
        method="POST",
        headers={"Xflow-Account": account_id},
        body=body,
    )

    account = get_xflow_account(client, settings, account_id)
    payout_addresses = _list_xflow_objects(
        client,
        "addresses",
        account_id,
        {"category": "user_payout", "linked_id": account_id},
    )
    persons = _list_xflow_objects(client, "persons", account_id)
    return build_connected_user_snapshot(account, payout_addresses, persons)


@router.post("/account/{account_id}/payout-address")
def create_payout_address(
    account_id: str,
    payload: CreatePayoutAddressPayload,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    client.request_json(
        "addresses",
        method="POST",
        headers={"Xflow-Account": account_id},
        body={
            "bank_account": {
                "domestic_credit": payload.bank.ifsc,
                "number": payload.bank.accountNumber,
                "type": "domestic_credit",
            },
            "billing_details": {
                "city": payload.bank.city,
                "country": "IN",
                "line1": payload.bank.line1,
                "postal_code": payload.bank.postalCode,
                "state": payload.bank.state,
            },
            "category": "user_payout",
            "currency": "INR",
            "linked_id": account_id,
            "linked_object": "account",
            "name": payload.bank.accountHolderName,
            "type": "bank_account",
        },
    )

    account = get_xflow_account(client, settings, account_id)
    payout_addresses = _list_xflow_objects(
        client,
        "addresses",
        account_id,
        {"category": "user_payout", "linked_id": account_id},
    )
    persons = _list_xflow_objects(client, "persons", account_id)
    return build_connected_user_snapshot(account, payout_addresses, persons)


@router.post("/account/{account_id}/activate")
def activate_account(
    account_id: str,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    account = get_xflow_account(client, settings, account_id)
    payout_addresses = _list_xflow_objects(
        client,
        "addresses",
        account_id,
        {"category": "user_payout", "linked_id": account_id},
    )
    persons = _list_xflow_objects(client, "persons", account_id)

    validation = validate_company_personnel_requirement(account, persons)
    if not validation["valid"]:
        raise ValueError(validation["error"])

    client.request_json(
        f"accounts/{account_id}/activate",
        method="POST",
        headers={"Xflow-Account": account_id},
    )
    refreshed_account = get_xflow_account(client, settings, account_id)
    return build_connected_user_snapshot(refreshed_account, payout_addresses, persons)


@router.post("/account/{account_id}/topup")
def topup_connected_user(
    account_id: str,
    payload: TopupPayload,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    transfer = create_connected_user_topup(client, settings, account_id, payload.model_dump(exclude_none=True))
    treasury_snapshot = get_connected_user_treasury_snapshot(client, settings, account_id)
    return {
        "balance": treasury_snapshot["balance"],
        "recentTopups": treasury_snapshot["recentTopups"],
        "topUpSourceAccountId": treasury_snapshot["topUpSourceAccountId"],
        "transfer": transfer,
        "treasuryWarning": treasury_snapshot["treasuryWarning"],
    }


@router.post("/connected-user/complete")
def complete_connected_user_onboarding(
    payload: MultiStepOnboardingPayload,
    request: Request,
    settings: Settings = Depends(get_settings),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    xflow_business_type = to_xflow_business_type(payload.basicInfo.businessType)
    account_id = payload.existingAccountId

    if account_id:
        current_account = get_xflow_account(client, settings, account_id)
    else:
        reusable_account = find_reusable_connected_user_account(
            client,
            settings,
            {
                "businessType": xflow_business_type,
                "dba": payload.basicInfo.dba,
                "email": payload.basicInfo.email,
                "legalName": payload.basicInfo.legalName,
            },
        )
        if reusable_account:
            account_id = reusable_account["id"]
            current_account = reusable_account
        else:
            created_account = client.request_json(
                "accounts",
                method="POST",
                body={
                    "business_details": {
                        "dba": payload.basicInfo.dba,
                        "email": payload.basicInfo.email,
                        "legal_name": payload.basicInfo.legalName,
                        "physical_address": {
                            "country": payload.aboutBusiness.registeredAddress.country,
                        },
                        "type": xflow_business_type,
                    },
                    "nickname": build_connected_user_nickname(
                        {
                            "dba": payload.basicInfo.dba,
                            "legalName": payload.basicInfo.legalName,
                        }
                    ),
                    "type": "user",
                },
            )
            account_id = created_account["id"]
            current_account = created_account

    if not _can_edit_connected_user_account(current_account.get("status")):
        account = get_xflow_account(client, settings, account_id)
        payout_addresses = _list_xflow_objects(
            client,
            "addresses",
            account_id,
            {"category": "user_payout", "linked_id": account_id},
        )
        persons = _list_xflow_objects(client, "persons", account_id)
        snapshot = build_connected_user_snapshot(account, payout_addresses, persons)
        snapshot["statusMessage"] = (
            f"Connected user is already {format_connected_user_status(account.get('status'))}. "
            "Editing is locked for this Xflow account state."
        )
        return snapshot

    nickname = build_connected_user_nickname(
        {
            "accountId": account_id,
            "dba": payload.basicInfo.dba,
            "existingNickname": current_account.get("nickname"),
            "legalName": payload.basicInfo.legalName,
        }
    )

    client.request_json(
        f"accounts/{account_id}",
        method="POST",
        headers={"Xflow-Account": account_id},
        body={
            "business_details": {
                **(current_account.get("business_details") or {}),
                "date_of_incorporation": payload.aboutBusiness.dateOfIncorporation,
                "dba": payload.basicInfo.dba,
                "email": payload.basicInfo.email,
                "estimated_monthly_volume": {
                    "amount": payload.fees.estimatedMonthlyVolume,
                    "currency": "USD",
                },
                "ids": {
                    **((current_account.get("business_details") or {}).get("ids") or {}),
                    "business": payload.businessIdentifiers.businessId,
                    "tax": payload.businessIdentifiers.pan,
                    "tax_gst": payload.businessIdentifiers.gst,
                },
                "legal_name": payload.basicInfo.legalName,
                "merchant_category_code": payload.fees.merchantCategoryCode,
                "merchant_size": payload.fees.merchantSize,
                "physical_address": {
                    **((current_account.get("business_details") or {}).get("physical_address") or {}),
                    "city": payload.aboutBusiness.registeredAddress.city,
                    "country": payload.aboutBusiness.registeredAddress.country,
                    "line1": payload.aboutBusiness.registeredAddress.line1,
                    "postal_code": payload.aboutBusiness.registeredAddress.postalCode,
                    "state": payload.aboutBusiness.registeredAddress.state,
                },
                "product_category": payload.aboutBusiness.productCategory,
                "product_description": payload.aboutBusiness.productDescription,
                "type": xflow_business_type,
                "website": str(payload.aboutBusiness.website),
            },
            "nickname": nickname,
            "purpose_code": [{"code": code} for code in payload.fees.purposeCodes],
            "tos_acceptance": {
                "ip": _get_request_ip(request),
                "time": int(time.time()),
                "user_agent": request.headers.get("user-agent") or "TradEdge Sandbox",
            },
        },
    )

    existing_people = _list_xflow_objects(client, "persons", account_id)
    desired_people = [
        {
            **_build_person_payload(
                payload.personalInfo.primaryDirector.model_dump(),
                business_type=xflow_business_type,
                is_primary_director=True,
            ),
            "roleLabel": "primary director",
        },
        {
            **_build_person_payload(
                payload.personalInfo.secondaryDirector.model_dump(),
                business_type=xflow_business_type,
                is_primary_director=False,
            ),
            "roleLabel": "secondary director",
        },
    ]

    validation = validate_company_personnel_requirement(
        {
            **current_account,
            "business_details": {
                **(current_account.get("business_details") or {}),
                "type": xflow_business_type,
            },
        },
        [{"relationship": person["relationship"]} for person in desired_people],
    )
    if not validation["valid"]:
        raise ValueError(validation["error"])

    used_person_ids: set[str] = set()
    for person in desired_people:
        role_label = person["roleLabel"]
        person_payload = {key: value for key, value in person.items() if key != "roleLabel"}
        existing_person = _find_existing_person(person_payload, existing_people, used_person_ids)

        if existing_person:
            used_person_ids.add(existing_person["id"])
            if not _is_updatable_person(existing_person):
                if not _person_matches_identity(existing_person, person_payload) or not _person_matches_relationships(
                    existing_person, person_payload
                ):
                    raise ValueError(
                        f"The {role_label} already exists in Xflow as a verified person and cannot be updated. "
                        "Start a new connected-user account if you need to change this person."
                    )
                continue

            client.request_json(
                f"persons/{existing_person['id']}",
                method="POST",
                headers={"Xflow-Account": account_id},
                body=person_payload,
            )
            continue

        client.request_json(
            "persons",
            method="POST",
            headers={"Xflow-Account": account_id},
            body=person_payload,
        )

    payout_addresses = _list_xflow_objects(
        client,
        "addresses",
        account_id,
        {"category": "user_payout", "linked_id": account_id},
    )
    if not payout_addresses:
        client.request_json(
            "addresses",
            method="POST",
            headers={"Xflow-Account": account_id},
            body={
                "bank_account": {
                    "domestic_credit": payload.bankDetails.ifsc,
                    "number": payload.bankDetails.accountNumber,
                    "type": "domestic_credit",
                },
                "billing_details": {
                    "city": payload.bankDetails.city,
                    "country": payload.aboutBusiness.registeredAddress.country,
                    "line1": payload.bankDetails.line1,
                    "postal_code": payload.bankDetails.postalCode,
                    "state": payload.bankDetails.state,
                },
                "category": "user_payout",
                "currency": "INR",
                "linked_id": account_id,
                "linked_object": "account",
                "name": payload.bankDetails.accountHolderName,
                "type": "bank_account",
            },
        )

    latest_account = get_xflow_account(client, settings, account_id)
    normalized_status = normalize_connected_user_status(latest_account.get("status"))
    if not is_connected_user_active(normalized_status) and normalized_status != "verifying":
        client.request_json(
            f"accounts/{account_id}/activate",
            method="POST",
            headers={"Xflow-Account": account_id},
        )

    account = get_xflow_account(client, settings, account_id)
    refreshed_payout_addresses = _list_xflow_objects(
        client,
        "addresses",
        account_id,
        {"category": "user_payout", "linked_id": account_id},
    )
    refreshed_people = _list_xflow_objects(client, "persons", account_id)
    snapshot = build_connected_user_snapshot(account, refreshed_payout_addresses, refreshed_people)
    snapshot["statusMessage"] = f"Connected user is now {format_connected_user_status(account.get('status'))}."
    return snapshot


@router.post("/create-partner")
def create_partner(
    payload: CreatePartnerPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    partner = client.request_json(
        "accounts",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
        body={
            "type": "partner",
            "nickname": payload.buyerName,
            "business_details": {
                "email": derive_buyer_email(payload.buyerName, payload.referenceId),
                "legal_name": payload.buyerName,
                "physical_address": {
                    "city": "Sandbox City",
                    "country": payload.buyerCountry,
                    "line1": "TradeEdge Test Lane",
                    "postal_code": "000000",
                    "state": "NA",
                },
                "type": "company",
            },
        },
    )

    activation_warning: str | None = None
    refreshed_partner = partner
    if _normalize((partner or {}).get("status")) == "draft":
        try:
            client.request_json(
                f"accounts/{partner['id']}/activate",
                method="POST",
                headers={"Xflow-Account": payload.exporterAccountId},
            )
            refreshed_partner = client.request_json(
                f"accounts/{partner['id']}",
                headers={"Xflow-Account": payload.exporterAccountId},
            )
            attempts = 0
            while attempts < 3 and _normalize((refreshed_partner or {}).get("status")) == "draft":
                time.sleep(1)
                refreshed_partner = client.request_json(
                    f"accounts/{partner['id']}",
                    headers={"Xflow-Account": payload.exporterAccountId},
                )
                attempts += 1
        except Exception as exc:
            activation_warning = f"Partner activation failed: {exc}"
            try:
                refreshed_partner = client.request_json(
                    f"accounts/{partner['id']}",
                    headers={"Xflow-Account": payload.exporterAccountId},
                )
            except Exception:
                refreshed_partner = partner

    return {"partner": refreshed_partner, "activationWarning": activation_warning}


@router.post("/create-partner-account")
def create_partner_account(
    payload: CreatePartnerAccountPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    partner = client.request_json(
        "accounts",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
        body={
            "type": "partner",
            "nickname": payload.nickname,
            **({"metadata": payload.metadata} if payload.metadata else {}),
            "business_details": {
                "email": payload.email,
                "legal_name": payload.legalName,
                "physical_address": {
                    "city": payload.address.city,
                    "country": payload.country,
                    "line1": payload.address.line1,
                    **({"line2": payload.address.line2} if payload.address.line2 else {}),
                    "postal_code": payload.address.postalCode,
                    "state": payload.address.state,
                },
                "type": payload.partnerType,
            },
        },
    )

    activation_warning: str | None = None
    refreshed_partner = partner
    if not partner.get("status") or _normalize(partner.get("status")) == "draft":
        try:
            client.request_json(
                f"accounts/{partner['id']}/activate",
                method="POST",
                headers={"Xflow-Account": payload.exporterAccountId},
            )
            refreshed_partner = client.request_json(
                f"accounts/{partner['id']}",
                headers={"Xflow-Account": payload.exporterAccountId},
            )
        except Exception as exc:
            activation_warning = f"Partner activation failed: {exc}"

    return {"activationWarning": activation_warning, "partner": refreshed_partner}


@router.post("/create-receivable")
def create_receivable(
    payload: CreateReceivablePayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    amount = f"{payload.amountUsd:.2f}"
    created_receivable = client.request_json(
        "receivables",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
        body={
            "account_id": payload.partnerId,
            "amount_maximum_reconcilable": amount,
            "currency": "USD",
            "description": payload.description or f"TradEdge receivable {payload.invoiceNumber}",
            "invoice": {
                "amount": amount,
                "creation_date": payload.invoiceDate,
                "currency": "USD",
                **({"document": payload.invoiceDocumentId} if payload.invoiceDocumentId else {}),
                **({"due_date": payload.dueDate} if payload.dueDate else {}),
                "reference_number": payload.invoiceNumber,
            },
            "metadata": {
                "invoice_id": payload.invoiceId,
                "source": "tradedge_fastapi",
                **(payload.metadata or {}),
            },
            "purpose_code": payload.purposeCode,
            "transaction_type": payload.transactionType,
        },
    )

    receivable = created_receivable
    confirmation_warning: str | None = None
    if not created_receivable.get("status") or _normalize(created_receivable.get("status")) == "draft":
        try:
            client.request_json(
                f"receivables/{created_receivable['id']}/confirm",
                method="POST",
                headers={"Xflow-Account": payload.exporterAccountId},
            )
            receivable = _refetch_receivable(client, payload.exporterAccountId, created_receivable["id"])
            if not receivable.get("status") or _normalize(receivable.get("status")) == "draft":
                confirmation_warning = (
                    "Receivable confirmation was requested, but the latest status is still Draft."
                )
        except Exception as exc:
            confirmation_warning = f"Confirmation failed: {exc}"
            try:
                receivable = _refetch_receivable(client, payload.exporterAccountId, created_receivable["id"], 2)
            except Exception:
                pass

            system_messages = receivable.get("system_message") or []
            if system_messages:
                messages = "; ".join(
                    f"{message.get('code')}: {message.get('message')}" for message in system_messages
                )
                confirmation_warning = f"{confirmation_warning} System messages: {messages}"

    partner = client.request_json(
        f"accounts/{payload.partnerId}",
        headers={"Xflow-Account": payload.exporterAccountId},
    )
    if partner.get("status") and _normalize(partner.get("status")) != "active":
        confirmation_warning = (
            f"{confirmation_warning} Partner account status: {partner.get('status')}."
            if confirmation_warning
            else f"Partner account status: {partner.get('status')}. Receivable may require active partner account."
        )

    try:
        exporter = client.request_json(
            f"accounts/{payload.exporterAccountId}",
            headers={"Xflow-Account": payload.exporterAccountId},
        )
        if exporter.get("status") and _normalize(exporter.get("status")) != "active":
            confirmation_warning = (
                f"{confirmation_warning} Exporter account status: {exporter.get('status')}."
                if confirmation_warning
                else f"Exporter account status: {exporter.get('status')}. Receivable may require active exporter account."
            )
    except Exception:
        pass

    return {
        "confirmationWarning": confirmation_warning,
        "partner": partner,
        "receivable": receivable,
    }


@router.post("/quotes")
def get_quotes(payload: ReceivableQuotePayload, client: XflowClient = Depends(get_xflow_client)) -> dict[str, Any]:
    quote = client.request_json(
        "quotes",
        headers={"Xflow-Account": payload.exporterAccountId},
        query={
            "buy.amount": "",
            "buy.currency": payload.buyCurrency,
            "sell.amount": payload.amount,
            "sell.currency": payload.sellCurrency,
            "type": payload.type,
        },
    )
    return {"quote": quote}


@router.post("/quote-locks")
def create_quote_lock(
    payload: ReceivableQuoteLockPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    quote_lock = client.request_json(
        "quote_locks",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
        body={
            "buy": {"currency": payload.buyCurrency},
            "lock_amount": {"amount": payload.amount, "currency": payload.sellCurrency},
            "lock_duration": payload.lockDuration,
            "lock_type": "live_booking",
            "sell": {"currency": payload.sellCurrency},
            "type": payload.type,
        },
    )
    return {"quoteLock": quote_lock}


@router.post("/receivables/reconcile")
def reconcile_receivable(
    payload: ReconcileReceivablePayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    headers = {"Xflow-Account": payload.exporterAccountId}
    reconciliation = client.request_json(
        f"receivables/{payload.receivableId}/reconcile",
        method="POST",
        headers=headers,
        body={
            "amount": payload.amount,
            **({"account_id": payload.debitAccountId} if payload.debitAccountId else {}),
            **({"quote_lock_id": payload.quoteLockId} if payload.quoteLockId else {}),
            **({"to": {"address_id": payload.addressId}} if payload.addressId else {}),
            **({"live_fx": payload.liveFx} if payload.liveFx else {}),
        },
    )
    receivable = client.request_json(
        f"receivables/{payload.receivableId}",
        headers=headers,
    )
    return {"receivable": receivable, "reconciliation": reconciliation}


@router.post("/receivables/reconcile/preview")
def preview_reconciliation(
    payload: PreviewReceivableReconciliationPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    preview = client.request_json(
        f"receivables/{payload.receivableId}/reconcile/preview",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
        body={
            "amount": payload.amount,
            **({"reconciliation_time": payload.reconciliationTime} if payload.reconciliationTime else {}),
            **({"to": {"address_id": payload.addressId}} if payload.addressId else {}),
            **({"live_fx": payload.liveFx} if payload.liveFx else {}),
        },
    )
    return {"preview": preview}


@router.post("/simulate-payment")
def simulate_payment(
    payload: SimulatePaymentPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    simulation = client.request_json(
        f"receivables/{payload.receivableId}/simulate-payment",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
    )
    receivable = client.request_json(
        f"receivables/{payload.receivableId}",
        headers={"Xflow-Account": payload.exporterAccountId},
    )
    return {"receivable": receivable, "simulation": simulation}


@router.post("/create-payout")
def create_payout(
    payload: CreatePayoutPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    payout = client.request_json(
        "payouts",
        method="POST",
        headers={"Xflow-Account": payload.exporterAccountId},
        body={
            "account_id": payload.exporterAccountId,
            "amount": f"{payload.amountInr:.2f}",
            "currency": "INR",
            "metadata": {
                "source": "tradedge_fastapi",
            },
            "reference_id": payload.referenceId,
        },
    )
    return {"payout": payout}


@router.post("/status")
def get_status(
    payload: StatusRequestPayload,
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    headers = {"Xflow-Account": payload.exporterAccountId}
    receivable = (
        client.request_json(f"receivables/{payload.receivableId}", headers=headers)
        if payload.receivableId
        else None
    )
    payout = client.request_json(f"payouts/{payload.payoutId}", headers=headers) if payload.payoutId else None
    return {
        "fetchedAt": datetime.now(timezone.utc).isoformat(),
        "payout": payout,
        "receivable": receivable,
    }


@router.post("/upload-file")
async def upload_file(
    exporterAccountId: str = Form(...),
    purpose: str = Form("finance_document"),
    file: UploadFile = File(...),
    client: XflowClient = Depends(get_xflow_client),
) -> dict[str, Any]:
    uploaded = client.upload_file(
        exporter_account_id=exporterAccountId,
        filename=file.filename or "upload.bin",
        content=await file.read(),
        purpose=purpose,
        content_type=file.content_type,
    )
    return {"file": uploaded}
