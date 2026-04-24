from __future__ import annotations


def derive_buyer_email(buyer_name: str, reference_id: str) -> str:
    domain = "@sandbox.tradedge.app"
    suffix = f"-{reference_id.lower()}"
    max_email_length = 50
    max_slug_length = max(1, max_email_length - len(domain) - len(suffix))
    slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in buyer_name)
    slug = "-".join(filter(None, slug.split("-")))[:max_slug_length]
    return f"{slug or 'buyer'}{suffix}{domain}"
