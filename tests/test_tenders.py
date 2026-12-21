"""Comprehensive unit tests for International Public Tenders (UK, Australia, Canada)."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx

from src.cli import main as cli_main
from src.normalizer import (
    matches_filters,
    normalize_canadabuys_row,
    normalize_ocds_release,
    parse_iso_datetime,
)
from src.sources import fetch_uk_fts

UK_FTS_RELEASE = {
    "ocid": "ocds-h6vhtk-07d755",
    "id": "120646-2026",
    "date": "2026-12-20T19:21:58Z",
    "tag": ["tender"],
    "buyer": {"name": "CENTRAL CO-OPERATIVE LEARNING TRUST"},
    "tender": {
        "id": "120646-2026",
        "title": "Central Co-operative Learning Trust: School Catering Services",
        "description": "Single catering services contract across nine schools.",
        "status": "active",
        "procurementMethod": "open",
        "mainProcurementCategory": "services",
        "classification": {"scheme": "CPV", "id": "55524000", "description": "School catering services"},
        "value": {"amount": 450000, "currency": "GBP"},
        "tenderPeriod": {"endDate": "2027-02-12T17:00:00Z"},
    },
}

UK_CF_RELEASE = {
    "ocid": "ocds-b5fd17-6dd02434-57e8-49ae-b459-e35821d64228",
    "id": "6bbf3eea-a6a8-4d10-a645-59e62ba9e9d8-924707",
    "date": "2026-12-18T22:51:40Z",
    "tag": ["award"],
    "buyer": {"name": "Cabinet Office"},
    "tender": {
        "id": "tender-1",
        "title": "Development of the Government Property Strategy 2027 - 2040",
        "description": "Consultancy partner for Government Property Strategy.",
        "status": "complete",
        "procurementMethod": "selective",
        "mainProcurementCategory": "services",
        "classification": {"scheme": "CPV", "id": "79900000", "description": "Miscellaneous business services"},
        "tenderPeriod": {"endDate": "2026-11-13T12:00:00Z"},
    },
    "awards": [
        {"id": "a1", "status": "active", "value": {"amount": 140000, "currency": "GBP"}}
    ],
}

AU_AUSTENDER_RELEASE = {
    "ocid": "prod-04f134a75496403ca28f5726c048db75",
    "id": "prod-04f134a75496403ca28f5726c048db75-2f39e753",
    "date": "2026-12-21T04:52:25Z",
    "tag": ["contract"],
    "parties": [
        {"id": "s1", "name": "Qiagen Pty Ltd", "roles": ["supplier"]},
        {"id": "b1", "name": "Department of Industry, Science and Resources", "roles": ["procuringEntity"]},
    ],
    "tender": {"id": "prod-04f134a75496403ca28f5726c048db75", "procurementMethod": "limited"},
    "contracts": [
        {
            "id": "CN4297189",
            "dateSigned": "2026-12-21T04:52:25Z",
            "title": "CON011427",
            "description": "Bioanalysis Service Agreement",
            "status": "active",
            "period": {"startDate": "2026-12-21T00:00:00Z", "endDate": "2029-12-30T13:00:00Z"},
            "value": {"currency": "AUD", "amount": "41981.50"},
            "items": [{"id": "i1", "classification": {"scheme": "UNSPSC", "id": "41100000"}}],
        }
    ],
}

AU_CANCELLED_RELEASE = {
    "ocid": "prod-cancelled-1",
    "id": "prod-cancelled-1-rel",
    "date": "2026-12-21T04:58:24Z",
    "parties": [{"id": "b2", "name": "Australian Bureau of Statistics", "roles": ["procuringEntity"]}],
    "tender": {"procurementMethod": "open"},
    "contracts": [
        {
            "id": "CN4297195",
            "dateSigned": "2026-12-21T04:58:24Z",
            "title": "ABS2026.248",
            "description": "Managed Detection Services",
            "status": "cancelled",
            "value": {"currency": "AUD", "amount": "198611.16"},
        }
    ],
}

CA_ROW = {
    "title-titre-eng": "PRCP0003743 - Collaborative Digital Design Platform",
    "referenceNumber-numeroReference": "MX-243101018440",
    "publicationDate-datePublication": "2026-12-18",
    "tenderClosingDate-appelOffresDateCloture": "2027-01-13T11:00:00",
    "tenderStatus-appelOffresStatut-eng": "Open",
    "procurementCategory-categorieApprovisionnement": "*SRV\n*GD",
    "unspscDescription-eng": "Software design services",
    "procurementMethod-methodeApprovisionnement-eng": "Competitive - Open bidding",
    "contractingEntityName-nomEntitContractante-eng": "Business Development Bank of Canada",
    "noticeURL-URLavis-eng": "https://www.merx.com/public/solicitations/4258760756/abstract?language=EN",
    "tenderDescription-descriptionAppelOffres-eng": "Seeking a collaborative digital design platform for UX/UI.",
}


class TestNormalizers(unittest.TestCase):
    def test_uk_fts_normalization(self) -> None:
        item = normalize_ocds_release("uk_fts", UK_FTS_RELEASE)
        self.assertEqual(item["source"], "uk_fts")
        self.assertEqual(item["country"], "GB")
        self.assertEqual(item["ocid"], "ocds-h6vhtk-07d755")
        self.assertEqual(item["noticeId"], "120646-2026")
        self.assertEqual(item["buyerName"], "CENTRAL CO-OPERATIVE LEARNING TRUST")
        self.assertEqual(item["status"], "open")
        self.assertEqual(item["valueAmount"], 450000.0)
        self.assertEqual(item["valueCurrency"], "GBP")
        self.assertEqual(item["procurementMethod"], "open")
        self.assertIn("School catering services (55524000)", item["categories"])
        self.assertEqual(item["url"], "https://www.find-tender.service.gov.uk/Notice/120646-2026")

    def test_uk_contracts_finder_normalization(self) -> None:
        item = normalize_ocds_release("uk_contracts_finder", UK_CF_RELEASE)
        self.assertEqual(item["source"], "uk_contracts_finder")
        self.assertEqual(item["country"], "GB")
        self.assertEqual(item["status"], "awarded")
        self.assertEqual(item["valueAmount"], 140000.0)
        self.assertEqual(item["valueCurrency"], "GBP")
        self.assertEqual(
            item["url"],
            "https://www.contractsfinder.service.gov.uk/Notice/6bbf3eea-a6a8-4d10-a645-59e62ba9e9d8",
        )

    def test_au_austender_normalization(self) -> None:
        item = normalize_ocds_release("au_austender", AU_AUSTENDER_RELEASE)
        self.assertEqual(item["source"], "au_austender")
        self.assertEqual(item["country"], "AU")
        self.assertEqual(item["noticeId"], "CN4297189")
        self.assertEqual(item["title"], "Bioanalysis Service Agreement (CON011427)")
        self.assertEqual(item["buyerName"], "Department of Industry, Science and Resources")
        self.assertEqual(item["status"], "awarded")
        self.assertAlmostEqual(item["valueAmount"], 41981.5)
        self.assertEqual(item["valueCurrency"], "AUD")
        self.assertEqual(item["categories"], ["UNSPSC:41100000"])
        self.assertIn("CN4297189", item["url"])

    def test_au_austender_cancelled_status(self) -> None:
        item = normalize_ocds_release("au_austender", AU_CANCELLED_RELEASE)
        self.assertEqual(item["status"], "cancelled")
        self.assertAlmostEqual(item["valueAmount"], 198611.16)

    def test_ca_canadabuys_normalization(self) -> None:
        item = normalize_canadabuys_row(CA_ROW)
        self.assertEqual(item["source"], "ca_canadabuys")
        self.assertEqual(item["country"], "CA")
        self.assertIsNone(item["ocid"])
        self.assertEqual(item["noticeId"], "MX-243101018440")
        self.assertEqual(item["status"], "open")
        self.assertEqual(item["buyerName"], "Business Development Bank of Canada")
        self.assertEqual(item["categories"], ["SRV", "GD", "Software design services"])
        self.assertEqual(item["url"], "https://www.merx.com/public/solicitations/4258760756/abstract?language=EN")

    def test_ca_canadabuys_fallback_url(self) -> None:
        row = dict(CA_ROW)
        row["noticeURL-URLavis-eng"] = ""
        item = normalize_canadabuys_row(row)
        self.assertEqual(
            item["url"],
            "https://canadabuys.canada.ca/en/tender-opportunities?search_api_fulltext=MX-243101018440",
        )


class TestFilters(unittest.TestCase):
    def setUp(self) -> None:
        self.open_item = normalize_ocds_release("uk_fts", UK_FTS_RELEASE)
        self.awarded_item = normalize_ocds_release("au_austender", AU_AUSTENDER_RELEASE)
        self.ca_item = normalize_canadabuys_row(CA_ROW)

    def test_keyword_matching_case_insensitive(self) -> None:
        self.assertTrue(matches_filters(self.open_item, keywords=["CATERING"]))
        self.assertTrue(matches_filters(self.open_item, keywords=["co-operative"]))
        self.assertTrue(matches_filters(self.open_item, keywords=["55524000"]))
        self.assertFalse(matches_filters(self.open_item, keywords=["cybersecurity", "solar"]))

    def test_min_value_filter(self) -> None:
        self.assertTrue(matches_filters(self.open_item, min_value=100000))
        self.assertFalse(matches_filters(self.open_item, min_value=500000))
        # Items without a value are excluded when min_value is set
        self.assertFalse(matches_filters(self.ca_item, min_value=1))

    def test_status_filter(self) -> None:
        self.assertTrue(matches_filters(self.open_item, status_filter="open"))
        self.assertFalse(matches_filters(self.open_item, status_filter="awarded"))
        self.assertTrue(matches_filters(self.awarded_item, status_filter="awarded"))
        self.assertTrue(matches_filters(self.awarded_item, status_filter="all"))

    def test_date_cutoff_filter(self) -> None:
        cutoff_before = datetime(2026, 12, 15, tzinfo=timezone.utc)
        cutoff_after = datetime(2026, 12, 22, tzinfo=timezone.utc)
        self.assertTrue(matches_filters(self.ca_item, cutoff_dt=cutoff_before))
        self.assertFalse(matches_filters(self.ca_item, cutoff_dt=cutoff_after))

    def test_parse_iso_datetime(self) -> None:
        self.assertIsNotNone(parse_iso_datetime("2026-12-18"))
        self.assertIsNotNone(parse_iso_datetime("2026-12-21T04:52:25Z"))
        self.assertIsNone(parse_iso_datetime(""))
        self.assertIsNone(parse_iso_datetime(None))


class TestSourceErrorHandling(unittest.TestCase):
    def test_rate_limit_error_reported_gracefully(self) -> None:
        mock_client = MagicMock(spec=httpx.AsyncClient)
        rate_resp = MagicMock()
        rate_resp.status_code = 429
        rate_resp.text = "The rate limit has been exceeded."
        rate_resp.headers = {}
        mock_client.get = AsyncMock(return_value=rate_resp)

        res = asyncio.run(
            fetch_uk_fts(
                mock_client,
                keywords=[],
                days_back=7,
                min_value=None,
                status_filter="all",
                max_items=5,
                now_utc=datetime(2026, 12, 21, tzinfo=timezone.utc),
            )
        )
        self.assertEqual(res.source, "uk_fts")
        self.assertEqual(res.items, [])
        self.assertIsNotNone(res.error)
        self.assertIn("Rate limited", res.error or "")


class TestCLIEndToEnd(unittest.TestCase):
    def test_cli_json_fixture_and_csv_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture_path = Path(tmp) / "uk_fts.json"
            out_csv = Path(tmp) / "out.csv"
            fixture_path.write_text(json.dumps({"releases": [UK_FTS_RELEASE]}), encoding="utf-8")

            rc = cli_main([
                "--sources", "uk_fts",
                "--fixture", str(fixture_path),
                "--keywords", "catering",
                "--days-back", "365",
                "--format", "csv",
                "--output", str(out_csv),
            ])
            self.assertEqual(rc, 0)
            rows = list(csv.DictReader(io.StringIO(out_csv.read_text(encoding="utf-8"))))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["noticeId"], "120646-2026")
            self.assertEqual(rows[0]["country"], "GB")

    def test_cli_canadabuys_csv_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture_path = Path(tmp) / "ca.csv"
            out_json = Path(tmp) / "out.json"
            with fixture_path.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(CA_ROW.keys()))
                writer.writeheader()
                writer.writerow(CA_ROW)

            rc = cli_main([
                "--sources", "ca_canadabuys",
                "--fixture", str(fixture_path),
                "--status", "open",
                "--days-back", "365",
                "--output", str(out_json),
            ])
            self.assertEqual(rc, 0)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["source"], "ca_canadabuys")
            self.assertEqual(data[0]["noticeId"], "MX-243101018440")


if __name__ == "__main__":
    unittest.main()
