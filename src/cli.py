"""Standalone CLI for International Public Tenders (UK, Australia, Canada)."""
from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .normalizer import (
    VALID_SOURCES,
    VALID_STATUS_FILTERS,
    matches_filters,
    normalize_canadabuys_row,
    normalize_ocds_release,
)
from .sources import fetch_all_sources

OUTPUT_FIELDS = [
    "source",
    "country",
    "ocid",
    "noticeId",
    "title",
    "description",
    "buyerName",
    "status",
    "publishedDate",
    "closingDate",
    "valueAmount",
    "valueCurrency",
    "procurementMethod",
    "categories",
    "url",
]


def _items_to_csv(items: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=OUTPUT_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for it in items:
        row = dict(it)
        if isinstance(row.get("categories"), list):
            row["categories"] = "; ".join(str(c) for c in row["categories"])
        writer.writerow(row)
    return buf.getvalue()


def _load_fixture(path: Path, source: str, *, keywords: list[str], min_value: float | None, status_filter: str, cutoff_dt: datetime | None, max_items: int) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8-sig")
    items: list[dict[str, Any]] = []
    if source == "ca_canadabuys" or path.suffix.lower() == ".csv":
        for row in csv.DictReader(io.StringIO(raw)):
            norm = normalize_canadabuys_row(row)
            if matches_filters(norm, keywords=keywords, min_value=min_value, status_filter=status_filter, cutoff_dt=cutoff_dt):
                items.append(norm)
                if len(items) >= max_items:
                    break
    else:
        data = json.loads(raw)
        releases = data.get("releases", data) if isinstance(data, dict) else data
        for rel in releases:
            if not isinstance(rel, dict):
                continue
            norm = normalize_ocds_release(source, rel)
            if matches_filters(norm, keywords=keywords, min_value=min_value, status_filter=status_filter, cutoff_dt=cutoff_dt):
                items.append(norm)
                if len(items) >= max_items:
                    break
    return items


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="intl-tenders",
        description="Search and normalize official public tenders from the UK, Australia, and Canada.",
    )
    p.add_argument(
        "-s",
        "--sources",
        default=",".join(VALID_SOURCES),
        help=f"Comma-separated sources ({','.join(VALID_SOURCES)})",
    )
    p.add_argument("-k", "--keywords", default="", help="Comma-separated case-insensitive keywords")
    p.add_argument("-d", "--days-back", type=int, default=7, help="Days back to search (default: 7)")
    p.add_argument("--min-value", type=float, default=None, help="Minimum contract/tender value")
    p.add_argument("--status", default="all", choices=list(VALID_STATUS_FILTERS), help="Status filter (default: all)")
    p.add_argument("-n", "--max-items", type=int, default=50, help="Max items per source (default: 50)")
    p.add_argument("-f", "--format", default="json", choices=["json", "csv"], help="Output format (default: json)")
    p.add_argument("-o", "--output", default="-", help="Output file path, or '-' for stdout")
    p.add_argument("--fixture", default=None, help="Optional local OCDS JSON or CanadaBuys CSV file to normalize offline")
    p.add_argument("--summary", action="store_true", help="Print JSON summary to stderr")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sources = [s.strip() for s in args.sources.split(",") if s.strip() in VALID_SOURCES]
    if not sources:
        print(f"No valid sources selected. Choose from: {', '.join(VALID_SOURCES)}", file=sys.stderr)
        return 2
    keywords = [k.strip() for k in args.keywords.split(",") if k.strip()]

    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    errors: dict[str, str] = {}

    if args.fixture:
        cutoff = datetime.now(timezone.utc) - timedelta(days=args.days_back) if args.days_back > 0 else None
        src = sources[0]
        items = _load_fixture(
            Path(args.fixture),
            src,
            keywords=keywords,
            min_value=args.min_value,
            status_filter=args.status,
            cutoff_dt=cutoff,
            max_items=args.max_items,
        )
        counts[src] = len(items)
    else:
        res_map = asyncio.run(
            fetch_all_sources(
                sources=sources,
                keywords=keywords,
                days_back=args.days_back,
                min_value=args.min_value,
                status_filter=args.status,
                max_items_per_source=args.max_items,
            )
        )
        for src in sources:
            sr = res_map.get(src)
            if sr:
                counts[src] = len(sr.items)
                items.extend(sr.items)
                if sr.error:
                    errors[src] = sr.error

    out_text = _items_to_csv(items) if args.format == "csv" else json.dumps(items, ensure_ascii=False, indent=2)
    if args.output == "-":
        sys.stdout.write(out_text)
        if not out_text.endswith("\n"):
            sys.stdout.write("\n")
    else:
        Path(args.output).write_text(out_text, encoding="utf-8")

    if args.summary:
        summary = {
            "sourcesQueried": sources,
            "countsBySource": counts,
            "totalReturned": len(items),
            "sourceErrors": errors,
        }
        print(json.dumps(summary, indent=2), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
