# International Public Tenders (UK, Australia & Canada)

**Search, filter, and normalize official government tenders and contract awards from UK Find a Tender, UK Contracts Finder, Australia AusTender, and Canada CanadaBuys into one unified OCDS-aligned schema — zero API keys required.**

> **What it is not:** not a bid-writing service or official bidding portal — it searches and normalizes official UK, Australia, and Canada OCDS tender notices. **Try it free in your browser:** [pandafederation.com/tools/intl-public-tenders/](https://pandafederation.com/tools/intl-public-tenders/). **Pricing:** free browser explorer & MIT CLI; Apify Actor is $0.001/tender (+ $0.00005 start).

- **Download ready-to-use CLI package (works now, zero API keys):** [GitHub Release v1.0.0](https://github.com/pandadad0214/international-public-tenders/releases/tag/v1.0.0)
- **Try it free in your browser (no signup):** [International Public Tenders Explorer](https://pandafederation.com/tools/intl-public-tenders/)
- **Apify Store (queued for public release):** Deployed and live-tested on Apify as `pandadad0214/international-public-tenders` (**$0.001 per returned tender**, $1.00 / 1,000 tenders + $0.00005 Actor start; free first 5s; $0 charged on no-match queries) — flipping public automatically once the next monthly Apify Store publication slot opens.

---

## Install & Use

### 1. One-Command Local CLI Install (Available Now)

Install the standalone CLI directly from [GitHub Release v1.0.0](https://github.com/pandadad0214/international-public-tenders/releases/tag/v1.0.0):

```bash
pip install https://github.com/pandadad0214/international-public-tenders/releases/download/v1.0.0/international_public_tenders-1.0.0-py3-none-any.whl
```

Fetch live tenders from the command line as JSON or CSV:

```bash
intl-tenders --sources uk_fts,uk_contracts_finder,au_austender,ca_canadabuys --days-back 7 --max-items 20 --summary
intl-tenders --sources uk_fts,ca_canadabuys --keywords "cloud,security" --status open --format csv -o tenders.csv
```

### 2. Run on Apify (Cloud / API / Scheduled Monitoring)

Once the public Apify Store slot opens (currently queued under Apify's monthly publication cap), run `pandadad0214/international-public-tenders` with your portals, keywords, lookback window, minimum value, and status filter:

```json
{
  "sources": ["uk_fts", "uk_contracts_finder", "au_austender", "ca_canadabuys"],
  "keywords": ["cybersecurity", "cloud", "software"],
  "daysBack": 7,
  "minValue": 50000,
  "status": "all",
  "maxItemsPerSource": 50
}
```

### 3. Use from AI Agents & MCP (Claude, Cursor, Copilot)

Connect the Apify MCP server (`https://mcp.apify.com`) with `pandadad0214/international-public-tenders` to monitor cross-border government RFPs, bid opportunities, and contract awards directly from an agent workflow.

---

## Verified Official Public Data Sources

| Source Key | Country | Official Portal | Feed Type | Notes |
| --- | --- | --- | --- | --- |
| `uk_fts` | `GB` | UK Find a Tender Service | OCDS 1.1 REST API | High-value UK public sector tenders & awards |
| `uk_contracts_finder` | `GB` | UK Contracts Finder | OCDS 1.1 REST API | Central & local UK government opportunities & awards |
| `au_austender` | `AU` | Australia AusTender | OCDS 1.1 REST API | Australian Government published contract notices (`contractPublished`) |
| `ca_canadabuys` | `CA` | Canada CanadaBuys | Open Data CSV | Federal & public-sector open tender notices |

All 4 feeds are official, public, no-key government procurement endpoints.

---

## Normalized Output Schema

Every dataset record shares the same 15 OCDS-aligned fields:

| Field | Type | Description |
| --- | --- | --- |
| `source` | string | `uk_fts`, `uk_contracts_finder`, `au_austender`, or `ca_canadabuys` |
| `country` | string | `GB`, `AU`, or `CA` |
| `ocid` | string \| null | Open Contracting ID (OCDS feeds) |
| `noticeId` | string | Portal notice or contract reference ID |
| `title` | string | Tender or contract title |
| `description` | string \| null | Scope summary or description |
| `buyerName` | string \| null | Contracting authority or agency |
| `status` | string | `open`, `awarded`, `closed`, `cancelled`, `planning`, or `unknown` |
| `publishedDate` | string \| null | Publication timestamp (ISO-8601) |
| `closingDate` | string \| null | Submission deadline or contract end date (ISO-8601) |
| `valueAmount` | number \| null | Estimated or awarded value |
| `valueCurrency` | string \| null | 3-letter currency code (`GBP`, `AUD`, etc.) |
| `procurementMethod` | string \| null | `open`, `selective`, `limited`, etc. |
| `categories` | string[] | CPV, UNSPSC, GSIN, or procurement category labels |
| `url` | string \| null | Direct link to the official notice |

A `SUMMARY` JSON record is also written to the Key-Value Store with `sourcesQueried`, `countsBySource`, `totalReturned`, and `sourceErrors`.

---

## Pricing (Pay-Per-Event on Apify)

- **Actor start (`apify-actor-start`):** $0.00005 per start (free first 5 seconds)
- **Tender returned (`tender-returned`):** $0.001 FREE ($1.00 / 1,000 tenders), $0.0009 BRONZE, $0.0008 SILVER, $0.0007 GOLD+
- **Zero charge on no-match queries:** `tender-returned` is only charged when normalized tenders are actually pushed to the dataset.

---

## For Developers

```bash
git clone https://github.com/pandadad0214/international-public-tenders.git
cd international-public-tenders
pip install -e .
python3 -m unittest discover -s tests -v
```

Built by [Panda Federation](https://pandafederation.com). MIT License.