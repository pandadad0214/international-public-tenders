"""Apify Actor entrypoint for International Public Tenders (UK, Australia, Canada)."""
from __future__ import annotations

from typing import Any

from apify import Actor

from .normalizer import VALID_SOURCES, VALID_STATUS_FILTERS
from .sources import fetch_all_sources

EVENT_NAME = "tender-returned"

NEXT_STEPS = [
    {
        "tool": "Dataset Merge, Dedupe & Clean",
        "url": "https://apify.com/pandadad0214/dataset-merge-dedupe",
        "why": "merge and deduplicate tenders across multiple scheduled runs or portals",
    },
    {
        "tool": "Panda Federation Tools (MCP)",
        "url": "https://github.com/pandadad0214/panda-federation-tools",
        "why": "connect 45+ public-data and procurement tools directly to Claude, Cursor, or any MCP client",
    },
]


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}

        raw_sources = inp.get("sources")
        if not raw_sources:
            sources = list(VALID_SOURCES)
        else:
            sources = [str(s).strip() for s in raw_sources if str(s).strip() in VALID_SOURCES]
            unknown = [str(s).strip() for s in raw_sources if str(s).strip() not in VALID_SOURCES]
            if unknown:
                Actor.log.warning(f"Ignoring unknown source key(s): {unknown}. Valid sources: {list(VALID_SOURCES)}")
            if not sources:
                await Actor.fail(status_message=f"No valid sources specified. Valid options: {list(VALID_SOURCES)}. Nothing was charged.")
                return

        keywords = [str(k).strip() for k in (inp.get("keywords") or []) if k and str(k).strip()]
        try:
            days_back = max(1, min(365, int(inp.get("daysBack") or 7)))
            min_value_raw = inp.get("minValue")
            min_value = float(min_value_raw) if min_value_raw is not None and str(min_value_raw).strip() != "" else None
            max_items_per_source = max(1, min(500, int(inp.get("maxItemsPerSource") or 50)))
        except (ValueError, TypeError) as exc:
            await Actor.fail(status_message=f"Invalid numeric input: {exc}. Nothing was charged.")
            return
        status_filter = str(inp.get("status") or "all").strip().lower()
        if status_filter not in VALID_STATUS_FILTERS:
            await Actor.fail(status_message=f"Invalid status filter {status_filter!r}. Must be one of {list(VALID_STATUS_FILTERS)}. Nothing was charged.")
            return

        Actor.log.info(
            f"Querying {len(sources)} source(s) {sources} | daysBack={days_back} | "
            f"status={status_filter} | keywords={keywords} | minValue={min_value} | maxPerSource={max_items_per_source}"
        )

        source_results = await fetch_all_sources(
            sources=sources,
            keywords=keywords,
            days_back=days_back,
            min_value=min_value,
            status_filter=status_filter,
            max_items_per_source=max_items_per_source,
        )

        all_items: list[dict[str, Any]] = []
        counts_by_source: dict[str, int] = {}
        source_errors: dict[str, str] = {}

        for src in sources:
            sr = source_results.get(src)
            if sr is None:
                counts_by_source[src] = 0
                source_errors[src] = "No result returned"
                continue
            counts_by_source[src] = len(sr.items)
            all_items.extend(sr.items)
            if sr.error:
                source_errors[src] = sr.error
                Actor.log.warning(f"Source {src} reported error: {sr.error}")

        # Push tenders in batches, charging tender-returned only for returned items (0 charge on no-match)
        pushed = 0
        batch_size = 100
        for i in range(0, len(all_items), batch_size):
            raw_batch = all_items[i : i + batch_size]
            batch = [
                {
                    **row,
                    "agentSummary": row.get("agentSummary")
                    or (
                        f"{row.get('title') or 'Tender'} ({row.get('country') or row.get('source') or 'intl'})"
                        + (f" — {row.get('buyer')}" if row.get('buyer') else "")
                        + (f"; status={row.get('status')}" if row.get('status') else "")
                        + (f"; deadline={row.get('deadlineDate')}" if row.get('deadlineDate') else "")
                    ),
                }
                for row in raw_batch
            ]
            charge_res = await Actor.push_data(batch, charged_event_name=EVENT_NAME)
            if charge_res is not None and getattr(charge_res, "event_charge_limit_reached", False):
                charged = getattr(charge_res, "charged_count", len(batch))
                pushed += charged
                Actor.log.warning("Maximum charge per run reached; stopping early.")
                break
            pushed += len(batch)

        takeaway = (
            f"Fetched {pushed} normalized public tender(s) across {len(sources)} source(s) "
            f"(counts: {counts_by_source})"
            + (f" with {len(source_errors)} source warning(s)." if source_errors else ".")
        )

        summary = {
            "sourcesQueried": sources,
            "countsBySource": counts_by_source,
            "totalReturned": pushed,
            "sourceErrors": source_errors,
            "filters": {
                "keywords": keywords,
                "daysBack": days_back,
                "minValue": min_value,
                "status": status_filter,
                "maxItemsPerSource": max_items_per_source,
            },
            "takeaway": takeaway,
            "nextStep": f"{NEXT_STEPS[0]['why'].capitalize()} with {NEXT_STEPS[0]['tool']}: {NEXT_STEPS[0]['url']}",
            "nextSteps": NEXT_STEPS,
        }
        await Actor.set_value("SUMMARY", summary)
        Actor.log.info(takeaway)
