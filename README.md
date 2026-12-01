# NEXORA Multi-category Research Worker — Phase 1

This is a **GitHub research-worker update, not a WordPress plugin**. It keeps the existing GitHub repository's `docs/nexora_dental_research.csv` public feed URL unchanged for compatibility with the configured NEXORA recurring feed, although that filename now represents mixed industry **research** records. NEXORA uses the `industry` column to identify the research category.

## Replaces these files in the GitHub repository

- `discover.py`
- `discover_test.py`
- `.github/workflows/discover.yml`

Do **not** upload this archive in WordPress. Leave NEXORA's current plugin and its 18-mailbox sending system unchanged. Back up the three GitHub files before replacing them. Commit to `main`, then test using **Actions → NEXORA open-place research feed → Run workflow → main**.

## How it runs

- The schedule is 03:17 UTC every day; GitHub may delay or skip scheduled jobs.
- Rotates across five Texas areas and five business categories: dental, real estate, accounting, legal services, home services.
- One research category and one bounded metro area per run. Each category gets five successive daily area scans, then moves to the next. **This is fixed research rotation, not a reliable real-time test that an industry is exhausted.**
- Only source records with a qualifying category and a single HTTPS business-website claim appear in the public CSV. A website claim is unverified, and public emails are intentionally stripped.
- The existing cross-category `state/overture_seen_ids.txt` prevents re-exporting the same Overture source ID.
- Each published CSV is capped at 500 records. If no new research records are found, the previous nonempty file remains available for WordPress deduplication.
- CSV header remains `business_name,industry,city,region,country,address,website,email,phone,source_url,source_name`.

## Important restrictions

- This **does not** approve marketing contact, opt anyone in, enroll recipients, change templates or send email.
- Multi-industry sending requires separately scoped, relevant campaigns, proper recipient eligibility, anti-duplication, opt-outs, suppression and actual provider allowance. Do not route non-dental research into the dental first-contact sequence.
- Other professions are not guaranteed to have sufficient published business contact details.
- Check source license attribution and verify source terms before using research data.
- Live GitHub Actions and WordPress ingestion were **not** tested here; only offline logic, syntax and YAML parsing.

## Verification

Check GitHub Actions logs for `Researching category=... area=...`. Then check CSV `industry` and the NEXORA recurring feed's last import result. The current NEXORA source only imports directory research, not authorized contacts, so a successful import does not prove replenishment of the sending queue.
