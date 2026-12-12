# 驗收測試：高風險待確認通知（#125 合併後重測）。
resource "google_service_account" "ingestion" {
  count        = var.ingestion_enabled ? 1 : 0
  account_id   = "parking-data-ingest"
  display_name = "Parking open-data ingestion"

  depends_on = [google_project_service.required_apis]
}

resource "google_storage_bucket_iam_member" "ingestion_writer" {
  count  = var.ingestion_enabled ? 1 : 0
  bucket = google_storage_bucket.state_snapshots.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.ingestion[0].email}"
}

resource "google_cloud_run_v2_job" "ingestion" {
  count    = var.ingestion_enabled ? 1 : 0
  name     = "parking-data-ingest"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1
    template {
      service_account = google_service_account.ingestion[0].email
      timeout         = "240s"
      max_retries     = 0

      containers {
        image   = var.ingestion_image
        command = ["python"]
        args    = ["-m", "app.ingest.td_carpark", "--archive-raw"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        env {
          name  = "GCS_STATE_BUCKET"
          value = "gs://${google_storage_bucket.state_snapshots.name}"
        }
        env {
          name  = "METER_REFRESH_ENABLED"
          value = "true"
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = length(trimspace(var.ingestion_image)) > 0
      error_message = "Set ingestion_image to a newly built server image containing --archive-raw before enabling ingestion."
    }
  }

  depends_on = [google_storage_bucket_iam_member.ingestion_writer]
}

resource "google_service_account" "ingestion_scheduler" {
  count        = var.ingestion_enabled ? 1 : 0
  account_id   = "parking-ingest-scheduler"
  display_name = "Scheduler for parking ingestion"

  depends_on = [google_project_service.required_apis]
}

resource "google_cloud_run_v2_job_iam_member" "ingestion_scheduler" {
  count    = var.ingestion_enabled ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.ingestion[0].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.ingestion_scheduler[0].email}"
}

# Hong Kong time. Windows are inclusive, and no two jobs fire on the same minute.
#
# Peak, every 5 minutes:
#   07:30–09:30 (first tick 07:30, last tick 09:30)
#   17:30–20:00 (first tick 17:30, last tick 20:00)
# Night, every 60 minutes across 01:00–06:00:
#   01:00, 02:00, 03:00, 04:00, 05:00, 06:00.
#   Quarter-hours inside that window (01:15–05:45) are not scheduled.
# All other time, every 15 minutes, and not on the peak or night instants above:
#   00:00–00:45, then 01:00 night;
#   06:15 after the 06:00 night tick; 07:15, then 07:30 peak;
#   09:45 after the 09:30 peak; 17:15, then 17:30 peak;
#   20:15 after the 20:00 peak.
#
# Keys daytime and overnight are the existing jobs. Only their schedule changes.
# Their GCP names stay parking-data-ingest and parking-data-ingest-overnight.
# Do not rename or remove those keys. Every other key only adds a job.
locals {
  ingestion_scheduler_jobs = {
    # Mid-day off-peak 10:00–16:45. Existing job; in-place schedule update.
    daytime = {
      gcp_name = "parking-data-ingest"
      schedule = "*/15 10-16 * * *"
    }
    # Night 01:00–06:00 on the hour. Existing job; in-place schedule update.
    overnight = {
      gcp_name = "parking-data-ingest-overnight"
      schedule = "0 1-6 * * *"
    }

    # Morning peak 07:30–07:55, the whole of hour 08, then 09:00–09:30.
    peak_am_7 = {
      gcp_name = "parking-data-ingest-peak-am-7"
      schedule = "30,35,40,45,50,55 7 * * *"
    }
    peak_am_8 = {
      gcp_name = "parking-data-ingest-peak-am-8"
      schedule = "*/5 8 * * *"
    }
    peak_am_9 = {
      gcp_name = "parking-data-ingest-peak-am-9"
      schedule = "0,5,10,15,20,25,30 9 * * *"
    }

    # Evening peak 17:30–17:55, hours 18–19, then the last tick 20:00.
    peak_pm_17 = {
      gcp_name = "parking-data-ingest-peak-pm-17"
      schedule = "30,35,40,45,50,55 17 * * *"
    }
    peak_pm_18_19 = {
      gcp_name = "parking-data-ingest-peak-pm-18-19"
      schedule = "*/5 18-19 * * *"
    }
    peak_pm_20 = {
      gcp_name = "parking-data-ingest-peak-pm-20"
      schedule = "0 20 * * *"
    }

    # Off-peak fillers around the boundaries. These lists omit the peak and night minutes.
    offpeak_6 = {
      gcp_name = "parking-data-ingest-offpeak-6"
      schedule = "15,30,45 6 * * *"
    }
    offpeak_7 = {
      gcp_name = "parking-data-ingest-offpeak-7"
      schedule = "0,15 7 * * *"
    }
    offpeak_9 = {
      gcp_name = "parking-data-ingest-offpeak-9"
      schedule = "45 9 * * *"
    }
    offpeak_17 = {
      gcp_name = "parking-data-ingest-offpeak-17"
      schedule = "0,15 17 * * *"
    }
    offpeak_20 = {
      gcp_name = "parking-data-ingest-offpeak-20"
      schedule = "15,30,45 20 * * *"
    }
    offpeak_21_23 = {
      gcp_name = "parking-data-ingest-offpeak-21-23"
      schedule = "*/15 21-23 * * *"
    }
    offpeak_0 = {
      gcp_name = "parking-data-ingest-offpeak-0"
      schedule = "*/15 0 * * *"
    }
  }
}

resource "google_cloud_scheduler_job" "ingestion" {
  for_each = var.ingestion_enabled ? local.ingestion_scheduler_jobs : {}

  name             = each.value.gcp_name
  description      = "Archive TD car park and meter feeds and refresh processed snapshots (${each.key} schedule)."
  region           = var.region
  schedule         = each.value.schedule
  time_zone        = "Asia/Hong_Kong"
  attempt_deadline = "30s"

  retry_config {
    retry_count = 0
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.ingestion[0].name}:run"

    oauth_token {
      service_account_email = google_service_account.ingestion_scheduler[0].email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.ingestion_scheduler]
}

moved {
  from = google_cloud_scheduler_job.ingestion[0]
  to   = google_cloud_scheduler_job.ingestion["daytime"]
}
