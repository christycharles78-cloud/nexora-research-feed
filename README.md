# NEXORA — Overture dental research feed (prototype)

This is a **companion research worker**, not a WordPress plugin replacement. Keep the working NEXORA plugin installed. The script uses the open Overture Maps Places release, filters dental categories, and writes **research-only business records** in the CSV columns accepted by NEXORA's existing recurring HTTPS feed. It intentionally omits emails, even if a source lists one: public listings are not outreach authorization or website-confirmed email evidence.

## Operation

A public GitHub repository can run `.github/workflows/discover.yml` on a weekly schedule without a paid data API key. It processes a bounded metro area (Austin by default), publishes a rotating, maximum-500-row `docs/nexora_dental_research.csv`, and remembers source place IDs to reduce repeated records. GitHub Actions access and resource limits depend on the account/repository; this has not been live tested.

After installing this project into an appropriately configured public GitHub repository, the raw CSV is normally available at:

`https://raw.githubusercontent.com/OWNER/REPOSITORY/main/docs/nexora_dental_research.csv`

Do not use that URL until the repository exists and the workflow has produced an actual file. In NEXORA, the *existing* recurring licensed feed accepts a permitted HTTPS URL. Confirm the dataset-specific rights, license and attribution before enabling automated reuse. The resulting records remain research-only; NEXORA's existing official-website evidence, suppression and independent eligibility checks still apply. Never infer campaign permission from Overture data.

The bulk GeoParquet extraction runs **outside Hostinger** because WordPress shared hosting is not suitable for repeatedly scanning cloud-scale geospatial files. No new NEXORA admin screens are required.

## Important limitations

- This is a prototype, not proof that 300 new dental businesses can be found every week. It depends on actual place coverage and websites in each geographic tile.
- This is **not** a source of 300 sendable emails; research rows deliberately contain no emails.
- `source_url` identifies the official dataset documentation; the distinct source place ID appears in `source_name`.
- Place websites are source claims, not yet independently confirmed official domains. NEXORA must still check evidence.
- It rotates five Texas metro bounding boxes across scheduled runs. These extents are research filters, not location proof. Expand only after checking coverage, costs and licensing.
- Redistributing open data may entail notice, attribution, and record-level license obligations. Review `sources[].license` of downloaded features before production reuse, and follow Overture's licensing terms.
- Public GitHub is public: do not store CRM contact histories, customer data, passwords, or secrets in this repository.
- If legal/source rights are uncertain, leave the recurring feed **disabled**.

## Testing

`python -m unittest discover_test.py`

`python discover.py --input-jsonl path/to/overture.jsonl --output /tmp/nexora.csv --seen /tmp/seen.txt`

## Docs

https://docs.overturemaps.org/guides/places/
https://docs.overturemaps.org/getting-data/

## Phase 2 integration note (2026-12-01)

The feed now **rotates** instead of appending forever. NEXORA v2.0.82.1 rejects feed CSVs with more than 500 rows or more than 1 MiB. On a successful run with new candidates, the public CSV is atomically replaced with up to 500 new records; the ID ledger remains durable. On a run without new records, the last nonempty CSV remains available and NEXORA's directory deduplication skips its old rows. This avoids zero-row errors but means the dashboard may show duplicate source rows when no fresh records are available.

To complete deployment: create/authorize a GitHub repository, add these files to its root, enable Actions write access, execute the workflow and verify the actual CSV URL serves raw CSV. Only then configure NEXORA's existing recurring licensed feed using that URL and the proper Overture Places license reference. This package is offline-tested, **not deployed**. No WordPress plugin replacement is needed.

This publishes only business research (no emails), and cannot guarantee fresh leads or marketing eligibility. No API keys or paid data services are required for the prototype, although hosting/Action quotas and download size must be monitored.
