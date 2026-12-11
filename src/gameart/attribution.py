from __future__ import annotations

from typing import Any

UNKNOWN_AUTHOR = "Unknown author"


def _is_cc0(license_name: str) -> bool:
    normalized = license_name.strip().upper()
    return normalized == "CC0" or normalized.startswith("CC0 ")


def _is_copyleft(license_name: str) -> bool:
    normalized = license_name.strip().upper()
    return any(
        token in normalized
        for token in ("GPL", "LGPL", "CC-BY-SA", "SA ")
    )


def build_attribution(
    title: str,
    author: str,
    licenses: list[str],
    url: str = "",
) -> dict[str, Any]:
    """Build structured attribution metadata and a ready-to-paste credit line."""
    clean_title = title.strip() or "Untitled Asset"
    clean_author = author.strip() or UNKNOWN_AUTHOR
    clean_licenses = [lic.strip() for lic in licenses if lic and lic.strip()]
    clean_url = url.strip()

    has_cc0 = any(_is_cc0(lic) for lic in clean_licenses)
    license_label = ", ".join(clean_licenses) if clean_licenses else "Unspecified license"
    url_suffix = f" — {clean_url}" if clean_url else ""

    if has_cc0:
        required = False
        credit_line = (
            f'"{clean_title}" by {clean_author} '
            f"(CC0 / Public Domain — attribution optional){url_suffix}"
        )
        notice = (
            "Public domain (CC0). Attribution is optional, though crediting the author "
            "is appreciated."
        )
    else:
        required = True
        credit_line = f'"{clean_title}" by {clean_author} ({license_label}){url_suffix}'
        if any(_is_copyleft(lic) for lic in clean_licenses):
            notice = (
                f"Attribution and share-alike/copyleft terms apply ({license_label}). "
                "Include the credit line and review license obligations before redistribution."
            )
        elif clean_licenses:
            notice = (
                f"Attribution required under {license_label}. "
                "Include the credit line in your project's credits."
            )
        else:
            notice = (
                "License metadata is unspecified. Verify licensing terms at the source URL "
                "and credit the author."
            )

    return {
        "required": required,
        "creditLine": credit_line,
        "licenses": clean_licenses,
        "author": clean_author,
        "sourceUrl": clean_url,
        "notice": notice,
    }
