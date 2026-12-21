"""Normalization and filtering for international public procurement feeds."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

VALID_SOURCES = ("uk_fts", "uk_contracts_finder", "au_austender", "ca_canadabuys")
VALID_STATUS_FILTERS = ("all", "open", "awarded")

SOURCE_COUNTRIES: dict[str, str] = {
    "uk_fts": "GB",
    "uk_contracts_finder": "GB",
    "au_austender": "AU",
    "ca_canadabuys": "CA",
}


def parse_iso_datetime(value: Any) -> datetime | None:
    """Parse an ISO-8601 date or datetime string into a UTC-aware datetime."""
    if not value or not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    # Handle trailing Z
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        # Try YYYY-MM-DD prefix
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
        if not m:
            return None
        try:
            dt = datetime.fromisoformat(m.group(1))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _clean_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _extract_ocds_buyer(release: dict[str, Any]) -> str | None:
    buyer = release.get("buyer")
    if isinstance(buyer, dict) and _clean_str(buyer.get("name")):
        return _clean_str(buyer.get("name"))
    parties = release.get("parties") or []
    if isinstance(parties, list):
        for role_pref in ("buyer", "procuringEntity"):
            for p in parties:
                if not isinstance(p, dict):
                    continue
                roles = p.get("roles") or []
                if isinstance(roles, list) and role_pref in roles and _clean_str(p.get("name")):
                    return _clean_str(p.get("name"))
    return None


def _extract_ocds_value(release: dict[str, Any]) -> tuple[float | None, str | None]:
    tender = release.get("tender") if isinstance(release.get("tender"), dict) else {}
    # 1. Tender value / minValue
    for key in ("value", "minValue"):
        val = tender.get(key)
        if isinstance(val, dict):
            amt = _parse_float(val.get("amount"))
            if amt is not None:
                return amt, _clean_str(val.get("currency"))
    # 2. Contracts value (AusTender puts value on contracts)
    contracts = release.get("contracts") or []
    if isinstance(contracts, list):
        for c in contracts:
            if isinstance(c, dict) and isinstance(c.get("value"), dict):
                amt = _parse_float(c["value"].get("amount"))
                if amt is not None:
                    return amt, _clean_str(c["value"].get("currency"))
    # 3. Awards value
    awards = release.get("awards") or []
    if isinstance(awards, list):
        for a in awards:
            if isinstance(a, dict) and isinstance(a.get("value"), dict):
                amt = _parse_float(a["value"].get("amount"))
                if amt is not None:
                    return amt, _clean_str(a["value"].get("currency"))
    return None, None


def _extract_ocds_categories(release: dict[str, Any]) -> list[str]:
    cats: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        s = _clean_str(val)
        if s and s.lower() not in seen:
            seen.add(s.lower())
            cats.append(s)

    tender = release.get("tender") if isinstance(release.get("tender"), dict) else {}
    _add(tender.get("mainProcurementCategory"))
    for c in tender.get("additionalProcurementCategories") or []:
        _add(c)

    def _add_classification(cls: Any) -> None:
        if not isinstance(cls, dict):
            return
        desc = _clean_str(cls.get("description"))
        cid = _clean_str(cls.get("id"))
        scheme = _clean_str(cls.get("scheme"))
        if desc and cid:
            _add(f"{desc} ({cid})")
        elif desc:
            _add(desc)
        elif cid:
            _add(f"{scheme}:{cid}" if scheme else cid)

    _add_classification(tender.get("classification"))
    for item in tender.get("items") or []:
        if isinstance(item, dict):
            _add_classification(item.get("classification"))
            for ac in item.get("additionalClassifications") or []:
                _add_classification(ac)

    for contract in release.get("contracts") or []:
        if isinstance(contract, dict):
            for item in contract.get("items") or []:
                if isinstance(item, dict):
                    _add_classification(item.get("classification"))

    return cats[:20]


def _normalize_ocds_status(source: str, release: dict[str, Any]) -> str:
    tender = release.get("tender") if isinstance(release.get("tender"), dict) else {}
    t_status = (_clean_str(tender.get("status")) or "").lower()
    tags = [str(t).lower() for t in (release.get("tag") or []) if t]
    awards = release.get("awards") or []
    contracts = release.get("contracts") or []

    # AusTender contractPublished feed is specifically published contract notices
    if source == "au_austender":
        if contracts and isinstance(contracts[0], dict):
            c_status = (_clean_str(contracts[0].get("status")) or "").lower()
            if c_status in ("cancelled", "terminated"):
                return "cancelled"
        return "awarded"

    if t_status in ("cancelled", "unsuccessful", "withdrawn"):
        return "cancelled"
    if t_status in ("active", "open"):
        return "open"
    if t_status in ("complete", "awarded"):
        return "awarded"
    if t_status == "planned":
        return "planning"
    if t_status == "closed":
        return "closed"

    # Fall back to awards/contracts/tags
    if any(isinstance(a, dict) and str(a.get("status", "")).lower() in ("active", "complete") for a in awards):
        return "awarded"
    if any(t in ("award", "awardupdate", "contract", "contractupdate") for t in tags):
        return "awarded"
    if any(t in ("tender", "tenderupdate") for t in tags):
        return "open"
    if any(t in ("planning", "planningupdate") for t in tags):
        return "planning"
    if contracts:
        return "awarded"
    return "unknown"


def _build_ocds_url(source: str, release: dict[str, Any], notice_id: str, ocid: str | None) -> str | None:
    tender = release.get("tender") if isinstance(release.get("tender"), dict) else {}
    # Prefer direct portal document/notice URL if present
    for doc in tender.get("documents") or []:
        if isinstance(doc, dict):
            u = _clean_str(doc.get("url"))
            if u and u.startswith(("http://", "https://")):
                if source == "uk_fts" and "find-tender.service.gov.uk" in u:
                    return u
                if source == "uk_contracts_finder" and "contractsfinder.service.gov.uk" in u:
                    return u

    if source == "uk_fts":
        # UK FTS notice IDs look like "012345-2026" or "ocds-h6vhtk-xxxx"
        m = re.search(r"(\d{6}-\d{4})", notice_id or "")
        if m:
            return f"https://www.find-tender.service.gov.uk/Notice/{m.group(1)}"
        if ocid:
            return f"https://www.find-tender.service.gov.uk/Search/Results?keywords={ocid}"
        return "https://www.find-tender.service.gov.uk/"

    if source == "uk_contracts_finder":
        for candidate in (_clean_str(tender.get("id")), notice_id):
            if candidate:
                m = re.match(r"^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", candidate)
                if m:
                    return f"https://www.contractsfinder.service.gov.uk/Notice/{m.group(1)}"
        if ocid:
            return f"https://www.contractsfinder.service.gov.uk/Search/Results?SearchType=1&Keywords={ocid}"
        return "https://www.contractsfinder.service.gov.uk/"

    if source == "au_austender":
        if notice_id:
            return f"https://www.tenders.gov.au/Search/CnAdvancedSearch?Keyword={notice_id}"
        return "https://www.tenders.gov.au/"

    return None


def normalize_ocds_release(source: str, release: dict[str, Any]) -> dict[str, Any]:
    """Normalize an OCDS 1.1 release (UK FTS, UK Contracts Finder, AusTender) to unified schema."""
    tender = release.get("tender") if isinstance(release.get("tender"), dict) else {}
    contracts = release.get("contracts") if isinstance(release.get("contracts"), list) else []
    awards = release.get("awards") if isinstance(release.get("awards"), list) else []
    first_contract = contracts[0] if contracts and isinstance(contracts[0], dict) else {}
    first_award = awards[0] if awards and isinstance(awards[0], dict) else {}

    ocid = _clean_str(release.get("ocid"))
    if source == "au_austender":
        notice_id = _clean_str(first_contract.get("id")) or _clean_str(release.get("id")) or ocid or ""
    else:
        notice_id = _clean_str(release.get("id")) or _clean_str(tender.get("id")) or ocid or ""

    title = (
        _clean_str(tender.get("title"))
        or _clean_str(first_contract.get("description"))
        or _clean_str(first_contract.get("title"))
        or _clean_str(first_award.get("title"))
        or notice_id
        or "Untitled Notice"
    )
    description = (
        _clean_str(tender.get("description"))
        or _clean_str(first_contract.get("description"))
        or _clean_str(first_award.get("description"))
    )
    # For AusTender, if title came from description and contract has a reference title, include it cleanly
    if source == "au_austender":
        c_title = _clean_str(first_contract.get("title"))
        c_desc = _clean_str(first_contract.get("description"))
        if c_desc and c_title and c_title != c_desc:
            title = f"{c_desc} ({c_title})"
            description = c_desc

    published_date = (
        _clean_str(tender.get("datePublished"))
        or _clean_str(first_contract.get("dateSigned"))
        or _clean_str(release.get("date"))
    )
    tender_period = tender.get("tenderPeriod") if isinstance(tender.get("tenderPeriod"), dict) else {}
    contract_period = first_contract.get("period") if isinstance(first_contract.get("period"), dict) else {}
    closing_date = _clean_str(tender_period.get("endDate")) or _clean_str(contract_period.get("endDate"))

    val_amount, val_currency = _extract_ocds_value(release)
    procurement_method = (
        _clean_str(tender.get("procurementMethod"))
        or _clean_str(tender.get("procurementMethodDetails"))
    )

    return {
        "source": source,
        "country": SOURCE_COUNTRIES.get(source, ""),
        "ocid": ocid,
        "noticeId": notice_id,
        "title": title,
        "description": description,
        "buyerName": _extract_ocds_buyer(release),
        "status": _normalize_ocds_status(source, release),
        "publishedDate": published_date,
        "closingDate": closing_date,
        "valueAmount": val_amount,
        "valueCurrency": val_currency if val_amount is not None else None,
        "procurementMethod": procurement_method,
        "categories": _extract_ocds_categories(release),
        "url": _build_ocds_url(source, release, notice_id, ocid),
    }


def _normalize_ca_status(raw: str | None) -> str:
    s = (raw or "").strip().lower()
    if s in ("open", "active"):
        return "open"
    if s in ("awarded", "award"):
        return "awarded"
    if s in ("cancelled", "canceled", "withdrawn"):
        return "cancelled"
    if s in ("closed", "expired"):
        return "closed"
    if s in ("planned", "planning"):
        return "planning"
    return s or "unknown"


def normalize_canadabuys_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize a CanadaBuys Open Data CSV row into the unified tender schema."""
    notice_id = (
        _clean_str(row.get("referenceNumber-numeroReference"))
        or _clean_str(row.get("solicitationNumber-numeroSollicitation"))
        or ""
    )
    title = (
        _clean_str(row.get("title-titre-eng"))
        or _clean_str(row.get("title-titre-fra"))
        or notice_id
        or "Untitled Notice"
    )
    description = (
        _clean_str(row.get("tenderDescription-descriptionAppelOffres-eng"))
        or _clean_str(row.get("tenderDescription-descriptionAppelOffres-fra"))
    )
    buyer_name = (
        _clean_str(row.get("contractingEntityName-nomEntitContractante-eng"))
        or _clean_str(row.get("endUserEntitiesName-nomEntitesUtilisateurFinal-eng"))
        or _clean_str(row.get("contractingEntityName-nomEntitContractante-fra"))
    )
    raw_status = _clean_str(row.get("tenderStatus-appelOffresStatut-eng"))
    published_date = _clean_str(row.get("publicationDate-datePublication"))
    closing_date = _clean_str(row.get("tenderClosingDate-appelOffresDateCloture"))
    procurement_method = (
        _clean_str(row.get("procurementMethod-methodeApprovisionnement-eng"))
        or _clean_str(row.get("procurementMethod-methodeApprovisionnement-fra"))
    )

    cats: list[str] = []
    seen: set[str] = set()
    for col in (
        "procurementCategory-categorieApprovisionnement",
        "unspscDescription-eng",
        "gsinDescription-nibsDescription-eng",
        "noticeType-avisType-eng",
    ):
        val = _clean_str(row.get(col))
        if val:
            parts = [p.lstrip("*").strip() for p in re.split(r"[\r\n]+", val)]
            for cleaned in parts:
                if cleaned and cleaned.lower() not in seen:
                    seen.add(cleaned.lower())
                    cats.append(cleaned)

    url = (
        _clean_str(row.get("noticeURL-URLavis-eng"))
        or _clean_str(row.get("noticeURL-URLavis-fra"))
        or (f"https://canadabuys.canada.ca/en/tender-opportunities?search_api_fulltext={notice_id}" if notice_id else None)
    )

    return {
        "source": "ca_canadabuys",
        "country": "CA",
        "ocid": None,
        "noticeId": notice_id,
        "title": title,
        "description": description,
        "buyerName": buyer_name,
        "status": _normalize_ca_status(raw_status),
        "publishedDate": published_date,
        "closingDate": closing_date,
        "valueAmount": None,
        "valueCurrency": None,
        "procurementMethod": procurement_method,
        "categories": cats,
        "url": url,
    }


def matches_filters(
    item: dict[str, Any],
    *,
    keywords: list[str] | None = None,
    min_value: float | None = None,
    status_filter: str = "all",
    cutoff_dt: datetime | None = None,
) -> bool:
    """Return True if a normalized tender item satisfies all active filters."""
    # Status filter
    sf = (status_filter or "all").strip().lower()
    if sf != "all":
        if (item.get("status") or "").lower() != sf:
            return False

    # Date cutoff filter (apply when publishedDate is parseable)
    if cutoff_dt is not None:
        pub_dt = parse_iso_datetime(item.get("publishedDate"))
        if pub_dt is not None and pub_dt < cutoff_dt:
            return False

    # Minimum value filter
    if min_value is not None:
        val = item.get("valueAmount")
        if val is None or float(val) < float(min_value):
            return False

    # Keywords filter (any keyword matches case-insensitively across title/description/buyer/categories)
    clean_kws = [k.strip().lower() for k in (keywords or []) if k and str(k).strip()]
    if clean_kws:
        haystack_parts = [
            item.get("title") or "",
            item.get("description") or "",
            item.get("buyerName") or "",
            " ".join(item.get("categories") or []),
        ]
        haystack = " ".join(haystack_parts).lower()
        if not any(kw in haystack for kw in clean_kws):
            return False

    return True
