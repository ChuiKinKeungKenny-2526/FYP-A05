# Standalone J1 occupancy capture (`history-occupancy-capture`, 15 schedulers) and
# adaptive context polling (`context-worker-poll`, `*/3` scheduler) Cloud Run Jobs
# have been retired and merged into `parking-data-ingest` (`--with-history --with-context`)
# in `ingestion.tf`.
#
# Project-wide Cloud Scheduler jobs remaining (3 total):
#   - parking-data-ingest-day   (*/15 7-23 * * *, Asia/Hong_Kong)
#   - parking-data-ingest-night (0 0-6 * * *, Asia/Hong_Kong)
#   - hkparking-secret-backup   (0 2 * * *, Asia/Hong_Kong)
#
# The shared service account `google_service_account.ingestion[0]` already holds
# `roles/storage.objectUser` on the entire `state_snapshots` bucket, so it can write
# `history/grid_occupancy/`, `state/context_*`, and `history/context/` without extra IAM.
# The standalone Python CLI entrypoints (`app.history`, `app.context_worker`) are kept
# intact so either task can be split back into a dedicated job if ever needed.
