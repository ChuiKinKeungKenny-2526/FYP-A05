# Non-secret pins for CI terraform plan, and for any later approved apply.
# Last updated on 2026-12-23 (Asia/Hong_Kong): ingestion_image synced to the PR #165 build (--with-history --with-context).
# If live ingest or the Cloud Run service template is changed on purpose,
# update this file in the same change and record the date and reason.
# This file is not permission to apply without a fresh reviewed plan.

project_id                 = "total-velocity-507606-q2"
region                     = "asia-east2"
state_snapshot_bucket_name = "total-velocity-507606-q2-state-snapshots"
ingestion_enabled          = true
ingestion_image            = "asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server@sha256:5f9cf54c86eab32e3c7299ad9ec991d2b1c074c57a2cf6b49d89a5f481c5ed96"
backend_secret_reload_ts   = "1795798559"
# Git pin for official Cloud Run traffic. Overrides variables.tf when set.
# Tag stays cand. A pin-only official apply cuts live traffic first; the
# recording pull request updates this assignment afterwards. This line is not
# a fresh probe of which revision is serving.
backend_traffic_revision = "backend-ai-service-00009-tfb"
