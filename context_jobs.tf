# J1 occupancy cold capture and adaptive 2-state context polling jobs.
# Reuses existing ingestion service accounts from ingestion.tf without modifying ingestion.tf.

resource "google_cloud_run_v2_job" "history_capture" {
  count    = var.ingestion_enabled ? 1 : 0
  name     = "history-occupancy-capture"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.ingestion[0].email
      timeout         = "180s"
      max_retries     = 0

      containers {
        image   = var.context_jobs_image
        command = ["python"]
        args    = ["-m", "app.history"]

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
        }

        env {
          name  = "GCS_STATE_BUCKET"
          value = "gs://${google_storage_bucket.state_snapshots.name}"
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = length(trimspace(var.context_jobs_image)) > 0 && strcontains(var.context_jobs_image, "@sha256:")
      error_message = "Set context_jobs_image to a digest-pinned server image before enabling context jobs."
    }
  }

  depends_on = [google_storage_bucket_iam_member.ingestion_writer]
}

resource "google_cloud_run_v2_job_iam_member" "history_capture_scheduler" {
  count    = var.ingestion_enabled ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.history_capture[0].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.ingestion_scheduler[0].email}"
}

resource "google_cloud_scheduler_job" "history_capture" {
  for_each = var.ingestion_enabled ? local.ingestion_scheduler_jobs : {}

  name             = "history-occupancy-capture-${replace(each.key, "_", "-")}"
  description      = "Capture immutable J1 occupancy history slot from published snapshots (${each.key} schedule)."
  region           = var.region
  schedule         = each.value.schedule
  time_zone        = "Asia/Hong_Kong"
  attempt_deadline = "30s"

  retry_config {
    retry_count = 0
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.history_capture[0].name}:run"

    oauth_token {
      service_account_email = google_service_account.ingestion_scheduler[0].email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.history_capture_scheduler]
}

resource "google_cloud_run_v2_job" "context_worker" {
  count    = var.ingestion_enabled ? 1 : 0
  name     = "context-worker-poll"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.ingestion[0].email
      timeout         = "180s"
      max_retries     = 0

      containers {
        image   = var.context_jobs_image
        command = ["python"]
        args    = ["-m", "app.context_worker", "--execute"]

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
        }

        env {
          name  = "GCS_STATE_BUCKET"
          value = "gs://${google_storage_bucket.state_snapshots.name}"
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = length(trimspace(var.context_jobs_image)) > 0 && strcontains(var.context_jobs_image, "@sha256:")
      error_message = "Set context_jobs_image to a digest-pinned server image before enabling context jobs."
    }
  }

  depends_on = [google_storage_bucket_iam_member.ingestion_writer]
}

resource "google_cloud_run_v2_job_iam_member" "context_worker_scheduler" {
  count    = var.ingestion_enabled ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.context_worker[0].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.ingestion_scheduler[0].email}"
}

resource "google_cloud_scheduler_job" "context_worker" {
  count = var.ingestion_enabled ? 1 : 0

  name             = "context-worker-poll"
  description      = "Lightweight 3-minute wakeup for adaptive 2-state context polling and context_history capture."
  region           = var.region
  schedule         = "*/3 * * * *"
  time_zone        = "Asia/Hong_Kong"
  attempt_deadline = "30s"

  retry_config {
    retry_count = 0
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.context_worker[0].name}:run"

    oauth_token {
      service_account_email = google_service_account.ingestion_scheduler[0].email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.context_worker_scheduler]
}
