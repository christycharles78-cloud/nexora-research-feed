NEXORA — GitHub multi-area dental research update
=================================================
This is NOT a WordPress plugin. It updates the existing GitHub repository:
https://github.com/christycharles78-cloud/nexora-research-feed

Update precisely these three files:
  1. Repo root: discover_multi.py (NEW)
  2. Repo root: enrich_verified.py (NEW)
  3. Existing .github/workflows/discover.yml (REPLACE WITH PROVIDED VERSION)

Keep existing discover.py, discover_test.py, docs/ and state/ unchanged.

The new workflow continues to publish immutable research-only CSV batches.
It searches two US dental metros sequentially per run (twice per day).
It then checks up to 400 source-listed official sites per run with eight
bounded research workers, checks robots.txt and same-host HTTPS pages, and
archives exact public on-domain role emails with their evidence page URLs.

IMPORTANT: The published email and evidence URL are only candidates.
NEXORA main CRM v2.0.83.15 re-verifies the actual page before it can
mark a role address verified. Native eligibility, suppressions, mailbox
limits and sending checks remain unchanged. This cannot guarantee 900
verified email addresses or 900 SMTP acceptances per day.

Do not set up a paid API. No new WordPress plugin is needed beyond the
single v2.0.83.15 main plugin replacement.

DEPLOYMENT (GitHub web UI):
 - Add/upload the two new Python files to repository root and commit.
 - Open .github/workflows/discover.yml, click Edit, replace contents with
   the version from this ZIP, and commit. This triggers a workflow run.
 - Go to Actions > NEXORA multi-area dental discovery and evidence.
 - Verify steps succeed and archive batches increase.
 - WordPress polls the existing source hourly; research-only evidence is
   only usable after the main CRM v2.0.83.15 is installed.

Deployment from ChatGPT is NOT complete: connected GitHub write operations
were refused with 403 Resource not accessible by integration. Thus this
archive must be applied through GitHub (or credentials with content-write
permission). No live repository files were changed in this chat.
