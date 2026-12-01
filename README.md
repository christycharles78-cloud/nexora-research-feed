# NEXORA — durable dental-only research feed

This replacement GitHub Actions worker rotates dental research across selected metropolitan bounding boxes in the US, Canada, UK, Ireland, France, Germany, Netherlands and Spain. Overture places are **business research only**; official websites and contacts require further validation. No mailing consent is inferred.

The workflow updates `docs/nexora_dental_research.csv` for backwards compatibility **and** writes each nonempty batch into immutable `docs/batches/batch_<digest>.csv` files, with a monotonic `docs/nexora_dental_batches.json` manifest. Version 2.0.83.6 of the WordPress CRM consumes up to three archived batches per hourly feed worker run. This prevents future overwritten feeds from being silently lost; it cannot recover batches overwritten before this deployment.

Do not upload this GitHub ZIP to WordPress. Replace `discover.py`, `discover_test.py`, `.github/workflows/discover.yml`, `README.md` in the `nexora-research-feed` GitHub repository, then run the workflow manually once. Existing `state/overture_seen_ids.txt` remains intact. Do not delete `docs` or `state`. Workflow continues on its daily schedule.

The category rotation from the prior multi-industry workflow is intentionally disabled; dental only. Published research records are **not email recipients**. Protect robots, source rights, applicable outreach law and SMTP provider capacity. Website source listings remain unverified.
