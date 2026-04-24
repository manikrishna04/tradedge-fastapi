from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.config import Settings


class XflowApiError(Exception):
    def __init__(self, message: str, status: int, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.details = details


class XflowClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _normalize_path(self, path: str) -> str:
        cleaned = path.lstrip("/")
        return cleaned[3:] if cleaned.startswith("v1/") else cleaned

    def _build_url(self, path: str) -> str:
        return f"{self.settings.normalized_xflow_base}/{self._normalize_path(path)}"

    def _build_headers(self, headers: dict[str, str] | None = None, has_json_body: bool = False) -> dict[str, str]:
        if not self.settings.xflow_secret_key:
            raise RuntimeError(
                "Missing Xflow configuration. Add XFLOW_SECRET_KEY before using tradedge-fastapi."
            )

        base_headers = {
            "Authorization": f"Bearer {self.settings.xflow_secret_key}",
        }
        if has_json_body:
            base_headers["Content-Type"] = "application/json"
        if headers:
            base_headers.update(headers)
        return base_headers

    def _serialize_params(self, query: dict[str, Any] | None) -> dict[str, Any]:
        if not query:
            return {}

        params: dict[str, Any] = {}
        for key, value in query.items():
            if value is None or value == "":
                continue
            params[key] = value
        return params

    @staticmethod
    def _extract_error_message(details: dict[str, Any] | None, fallback: str) -> str:
        if not details:
            return fallback

        errors = details.get("errors")
        if isinstance(errors, list) and errors:
            first_error = errors[0] or {}
            if isinstance(first_error, dict):
                return str(first_error.get("message") or first_error.get("code") or fallback)

        return fallback

    def request_json(
        self,
        path: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
    ) -> Any:
        url = self._build_url(path)

        try:
            response = httpx.request(
                method=method,
                url=url,
                headers=self._build_headers(headers, has_json_body=body is not None),
                content=json.dumps(body) if body is not None else None,
                params=self._serialize_params(query),
                timeout=self.settings.request_timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise XflowApiError(str(exc), 502, None) from exc

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if response.is_error:
            details = payload if isinstance(payload, dict) else None
            raise XflowApiError(
                self._extract_error_message(details, "Xflow request failed."),
                response.status_code,
                details,
            )

        return payload

    def upload_file(
        self,
        *,
        exporter_account_id: str,
        filename: str,
        content: bytes,
        purpose: str,
        content_type: str | None = None,
    ) -> Any:
        url = self._build_url("files")
        files = {
            "file": (filename, content, content_type or "application/octet-stream"),
        }
        data = {
            "payload": json.dumps({"purpose": purpose}),
        }

        try:
            response = httpx.post(
                url,
                headers=self._build_headers({"Xflow-Account": exporter_account_id}),
                files=files,
                data=data,
                timeout=self.settings.request_timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise XflowApiError(str(exc), 502, None) from exc

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if response.is_error:
            details = payload if isinstance(payload, dict) else None
            raise XflowApiError(
                self._extract_error_message(details, "Could not upload file to Xflow."),
                response.status_code,
                details,
            )

        return payload
