"""Official live public procurement feed fetchers (UK, Australia, Canada)."""
from __future__ import annotations

import asyncio
import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from .normalizer import (
    VALID_SOURCES,
    matches_filters,
    normalize_canadabuys_row,
    normalize_ocds_release,
)

USER_AGENT = "PandaFederation-IntlTenders/1.0 (+https://pandafederation.com)"

UK_FTS_URL = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
UK_CF_URL = "https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search"
AU_AUSTENDER_BASE = "https://api.tenders.gov.au/ocds/findByDates/contractPublished"
CA_OPEN_CSV_URL = "https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv"
CA_NEW_CSV_URL = "https://canadabuys.canada.ca/opendata/pub/newTenderNotice-nouvelAvisAppelOffres.csv"

MAX_PAGES_PER_SOURCE = 5


@dataclass
class SourceResult:
    source: str
    items: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


def _fmt_utc_iso(dt: datetime, *, with_z: bool = True) -> str:
    s = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{s}Z" if with_z else s


async def _get_json_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any] | None = None,
    *,
    max_retries: int = 2,
) -> dict[str, Any]:
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        resp = await client.get(url, params=params)
        text_preview = resp.text[:200] if resp.text else ""
        is_rate_limit = resp.status_code == 429 or "rate limit" in text_preview.lower()
        if is_rate_limit:
            last_err = f"HTTP {resp.status_code}: {text_preview.strip()}"
            if attempt < max_retries:
                retry_after = resp.headers.get("Retry-After")
                delay = 3.0 * (attempt + 1)
                if retry_after and retry_after.isdigit():
                    delay = min(float(retry_after), 15.0)
                await asyncio.sleep(delay)
                continue
            raise RuntimeError(f"Rate limited by upstream API ({last_err})")
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {text_preview.strip()}")
        try:
            data = resp.json()
        except Exception as exc:
            raise RuntimeError(f"Invalid JSON response: {exc} ({text_preview.strip()})") from exc
        if not isinstance(data, dict):
            raise RuntimeError("Unexpected non-object JSON payload")
        return data
    raise RuntimeError(last_err or "Request failed")


async def _fetch_ocds_paginated(
    client: httpx.AsyncClient,
    *,
    source: str,
    initial_url: str,
    initial_params: dict[str, Any] | None,
    keywords: list[str],
    min_value: float | None,
    status_filter: str,
    cutoff_dt: datetime,
    max_items: int,
    page_delay_s: float = 0.5,
) -> SourceResult:
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    next_url: str | None = initial_url
    params: dict[str, Any] | None = initial_params

    try:
        for page in range(MAX_PAGES_PER_SOURCE):
            if not next_url or len(items) >= max_items:
                break
            if page > 0 and page_delay_s > 0:
                await asyncio.sleep(page_delay_s)

            payload = await _get_json_with_retry(client, next_url, params=params)
            params = None  # Subsequent pages use full links.next URL

            releases = payload.get("releases") or []
            if not isinstance(releases, list) or not releases:
                break

            for rel in releases:
                if not isinstance(rel, dict):
                    continue
                norm = normalize_ocds_release(source, rel)
                nid = norm.get("noticeId") or ""
                if nid and nid in seen_ids:
                    continue
                if not matches_filters(
                    norm,
                    keywords=keywords,
                    min_value=min_value,
                    status_filter=status_filter,
                    cutoff_dt=cutoff_dt,
                ):
                    continue
                if nid:
                    seen_ids.add(nid)
                items.append(norm)
                if len(items) >= max_items:
                    break

            links = payload.get("links")
            next_url = links.get("next") if isinstance(links, dict) else None
    except Exception as exc:
        return SourceResult(source=source, items=items, error=str(exc))

    return SourceResult(source=source, items=items)


async def fetch_uk_fts(
    client: httpx.AsyncClient,
    *,
    keywords: list[str],
    days_back: int,
    min_value: float | None,
    status_filter: str,
    max_items: int,
    now_utc: datetime,
) -> SourceResult:
    cutoff = now_utc - timedelta(days=days_back)
    page_limit = min(100, max(20, max_items * 2 if (keywords or min_value is not None or status_filter != "all") else max_items))
    return await _fetch_ocds_paginated(
        client,
        source="uk_fts",
        initial_url=UK_FTS_URL,
        initial_params={"limit": page_limit, "updatedFrom": _fmt_utc_iso(cutoff, with_z=False)},
        keywords=keywords,
        min_value=min_value,
        status_filter=status_filter,
        cutoff_dt=cutoff,
        max_items=max_items,
        page_delay_s=1.2,
    )


async def fetch_uk_contracts_finder(
    client: httpx.AsyncClient,
    *,
    keywords: list[str],
    days_back: int,
    min_value: float | None,
    status_filter: str,
    max_items: int,
    now_utc: datetime,
) -> SourceResult:
    cutoff = now_utc - timedelta(days=days_back)
    page_limit = min(100, max(20, max_items * 2 if (keywords or min_value is not None or status_filter != "all") else max_items))
    return await _fetch_ocds_paginated(
        client,
        source="uk_contracts_finder",
        initial_url=UK_CF_URL,
        initial_params={"size": page_limit, "publishedFrom": _fmt_utc_iso(cutoff, with_z=True)},
        keywords=keywords,
        min_value=min_value,
        status_filter=status_filter,
        cutoff_dt=cutoff,
        max_items=max_items,
        page_delay_s=1.2,
    )


async def fetch_au_austender(
    client: httpx.AsyncClient,
    *,
    keywords: list[str],
    days_back: int,
    min_value: float | None,
    status_filter: str,
    max_items: int,
    now_utc: datetime,
) -> SourceResult:
    # AusTender contractPublished only emits awarded/cancelled contracts; skip network call if user strictly wants open
    if status_filter == "open":
        return SourceResult(source="au_austender", items=[])
    cutoff = now_utc - timedelta(days=days_back)
    url = f"{AU_AUSTENDER_BASE}/{_fmt_utc_iso(cutoff, with_z=True)}/{_fmt_utc_iso(now_utc, with_z=True)}"
    return await _fetch_ocds_paginated(
        client,
        source="au_austender",
        initial_url=url,
        initial_params=None,
        keywords=keywords,
        min_value=min_value,
        status_filter=status_filter,
        cutoff_dt=cutoff,
        max_items=max_items,
        page_delay_s=0.3,
    )


async def fetch_ca_canadabuys(
    client: httpx.AsyncClient,
    *,
    keywords: list[str],
    days_back: int,
    min_value: float | None,
    status_filter: str,
    max_items: int,
    now_utc: datetime,
) -> SourceResult:
    # CanadaBuys open tender CSV contains open tenders without disclosed dollar values
    if status_filter == "awarded" or min_value is not None:
        return SourceResult(source="ca_canadabuys", items=[])

    cutoff = now_utc - timedelta(days=days_back)
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    try:
        resp = await client.get(CA_OPEN_CSV_URL, timeout=45.0)
        if resp.status_code >= 400:
            # Fallback to newTenderNotice CSV
            resp = await client.get(CA_NEW_CSV_URL, timeout=30.0)
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code} fetching CanadaBuys CSV")

        text = resp.content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            norm = normalize_canadabuys_row(row)
            nid = norm.get("noticeId") or ""
            if nid and nid in seen_ids:
                continue
            if not matches_filters(
                norm,
                keywords=keywords,
                min_value=min_value,
                status_filter=status_filter,
                cutoff_dt=cutoff,
            ):
                continue
            if nid:
                seen_ids.add(nid)
            items.append(norm)
            if len(items) >= max_items:
                break
    except Exception as exc:
        return SourceResult(source="ca_canadabuys", items=items, error=str(exc))

    return SourceResult(source="ca_canadabuys", items=items)


async def fetch_all_sources(
    *,
    sources: list[str],
    keywords: list[str] | None = None,
    days_back: int = 7,
    min_value: float | None = None,
    status_filter: str = "all",
    max_items_per_source: int = 50,
    now_utc: datetime | None = None,
) -> dict[str, SourceResult]:
    """Query requested official procurement sources and return per-source SourceResults."""
    now = now_utc or datetime.now(timezone.utc)
    kws = [str(k).strip() for k in (keywords or []) if k and str(k).strip()]
    requested = [s for s in sources if s in VALID_SOURCES]
    results: dict[str, SourceResult] = {}

    async with httpx.AsyncClient(
        timeout=30.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/csv, */*"},
    ) as client:
        # Run UK sources sequentially to respect UK Crown Commercial Service rate limits,
        # while running AU and CA concurrently alongside the UK sequence.
        uk_sources = [s for s in requested if s in ("uk_fts", "uk_contracts_finder")]
        other_sources = [s for s in requested if s not in ("uk_fts", "uk_contracts_finder")]

        async def _run_uk() -> list[SourceResult]:
            out: list[SourceResult] = []
            for idx, src in enumerate(uk_sources):
                if idx > 0:
                    await asyncio.sleep(1.5)
                if src == "uk_fts":
                    out.append(await fetch_uk_fts(
                        client, keywords=kws, days_back=days_back, min_value=min_value,
                        status_filter=status_filter, max_items=max_items_per_source, now_utc=now,
                    ))
                elif src == "uk_contracts_finder":
                    out.append(await fetch_uk_contracts_finder(
                        client, keywords=kws, days_back=days_back, min_value=min_value,
                        status_filter=status_filter, max_items=max_items_per_source, now_utc=now,
                    ))
            return out

        async def _run_other(src: str) -> SourceResult:
            if src == "au_austender":
                return await fetch_au_austender(
                    client, keywords=kws, days_back=days_back, min_value=min_value,
                    status_filter=status_filter, max_items=max_items_per_source, now_utc=now,
                )
            if src == "ca_canadabuys":
                return await fetch_ca_canadabuys(
                    client, keywords=kws, days_back=days_back, min_value=min_value,
                    status_filter=status_filter, max_items=max_items_per_source, now_utc=now,
                )
            return SourceResult(source=src, error=f"Unsupported source: {src}")

        tasks: list[Any] = []
        if uk_sources:
            tasks.append(_run_uk())
        for src in other_sources:
            tasks.append(_run_other(src))

        gathered = await asyncio.gather(*tasks)
        for entry in gathered:
            if isinstance(entry, list):
                for sr in entry:
                    results[sr.source] = sr
            elif isinstance(entry, SourceResult):
                results[entry.source] = entry

    return results
