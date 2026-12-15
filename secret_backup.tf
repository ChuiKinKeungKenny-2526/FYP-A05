# Daily copies of undestroyed Secret Manager versions.
# The serving Cloud Run service and its digest pin are not part of this file.
# No retention lock: a locked retention policy cannot be shortened or removed.

locals {
  secret_backup_bucket_name = "total-velocity-507606-q2-secret-backups"
  # linux/amd64 nonroot image. Digest inspected 2026-11-29. Not the serving image.
  secret_backup_image = "gcr.io/distroless/python3-debian12@sha256:0f8ca62dea61023c1fe02e445bd154ee02b2d97aec377f965ae3c641ec838e61"
  # Official apply identity. serviceAccountUser below is deploy-time actAs only.
  terraform_apply_service_account = "fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com"
  # Literal emails stay known at plan time. account_id@project is the GCP form.
  secret_backup_runtime_email   = "fyp-secret-backup@${var.project_id}.iam.gserviceaccount.com"
  secret_backup_scheduler_email = "fyp-secret-backup-scheduler@${var.project_id}.iam.gserviceaccount.com"
  # Standing human restore access, already live since 2026-11-29 20:52 HKT.
  # Bucket-scoped objectViewer only. Not project Owner/Editor/Viewer.
  secret_backup_object_viewers = toset([
    "user:chowenochcyn@gmail.com",
    "user:goo123123jimmy@gmail.com",
  ])
}

resource "google_storage_bucket" "secret_backups" {
  name                        = local.secret_backup_bucket_name
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  versioning {
    enabled = true
  }

  # Explicit 7-day soft delete, same as the snapshot bucket. This is not a lock.
  soft_delete_policy {
    retention_duration_seconds = 604800
  }

  # Live objects and noncurrent generations both expire about 90 days after creation.
  lifecycle_rule {
    action {
      type = "Delete"
    }

    condition {
      age        = 90
      with_state = "ANY"
    }
  }

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = local.secret_backup_bucket_name != var.state_snapshot_bucket_name
      error_message = "Secret backups must not use the state snapshot bucket."
    }
  }

  depends_on = [google_project_service.required_apis]
}

# objectCreator can write objects and read the create response. It cannot list or download.
# Same backup-job grant as before. Additive member, not a bucket-wide policy.
resource "google_storage_bucket_iam_member" "secret_backup_creator" {
  bucket = google_storage_bucket.secret_backups.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${local.secret_backup_runtime_email}"

  depends_on = [google_service_account.secret_backup]
}

# Authoritative only for roles/storage.objectViewer. A later official apply puts
# these two user: members back if they disappear, and does not rewrite objectCreator.
# Do not replace this with google_storage_bucket_iam_policy: that resource
# replaces the whole bucket policy.
resource "google_storage_bucket_iam_binding" "secret_backup_object_viewer" {
  bucket  = google_storage_bucket.secret_backups.name
  role    = "roles/storage.objectViewer"
  members = local.secret_backup_object_viewers

  lifecycle {
    precondition {
      condition = (
        length(local.secret_backup_object_viewers) == 2
        && alltrue([
          for member in local.secret_backup_object_viewers :
          startswith(member, "user:") && !strcontains(member, "gserviceaccount.com")
        ])
      )
      error_message = "Backup-bucket objectViewer is only the two standing user: members."
    }
  }
}

# Forget the old whole-bucket policy without deleting it. A destroy would
# SetIamPolicy to empty and strip the live objectCreator and objectViewer bindings.
removed {
  from = google_storage_bucket_iam_policy.secret_backups

  lifecycle {
    destroy = false
  }
}

import {
  to = google_storage_bucket_iam_member.secret_backup_creator
  id = "b/${local.secret_backup_bucket_name} roles/storage.objectCreator serviceAccount:${local.secret_backup_runtime_email}"
}

import {
  to = google_storage_bucket_iam_binding.secret_backup_object_viewer
  id = "b/${local.secret_backup_bucket_name} roles/storage.objectViewer"
}

resource "google_service_account" "secret_backup" {
  account_id   = "fyp-secret-backup"
  display_name = "Secret Manager backup"

  depends_on = [google_project_service.required_apis]
}

resource "google_service_account" "secret_backup_scheduler" {
  account_id   = "fyp-secret-backup-scheduler"
  display_name = "Scheduler for Secret Manager backup"

  depends_on = [google_project_service.required_apis]
}

# secretAccessor can read version payloads but cannot list versions.
# viewer on these two secrets lists version metadata and does not include access.
resource "google_secret_manager_secret_iam_member" "secret_backup_api_key_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.internal_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${local.secret_backup_runtime_email}"

  depends_on = [google_service_account.secret_backup]
}

resource "google_secret_manager_secret_iam_member" "secret_backup_api_key_viewer" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.internal_api_key.secret_id
  role      = "roles/secretmanager.viewer"
  member    = "serviceAccount:${local.secret_backup_runtime_email}"

  depends_on = [google_service_account.secret_backup]
}

resource "google_secret_manager_secret_iam_member" "secret_backup_crowd_hash_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.crowd_ip_hash_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${local.secret_backup_runtime_email}"

  depends_on = [google_service_account.secret_backup]
}

resource "google_secret_manager_secret_iam_member" "secret_backup_crowd_hash_viewer" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.crowd_ip_hash_secret.secret_id
  role      = "roles/secretmanager.viewer"
  member    = "serviceAccount:${local.secret_backup_runtime_email}"

  depends_on = [google_service_account.secret_backup]
}

resource "google_service_account_iam_member" "secret_backup_apply_act_as" {
  service_account_id = "projects/${var.project_id}/serviceAccounts/${local.secret_backup_runtime_email}"
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.terraform_apply_service_account}"

  depends_on = [google_service_account.secret_backup]

  lifecycle {
    precondition {
      condition = (
        local.terraform_apply_service_account == "fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com"
        && !strcontains(local.terraform_apply_service_account, "fyp-secret-backup")
        && !strcontains(local.terraform_apply_service_account, "fyp-terraform-plan")
        && !strcontains(local.terraform_apply_service_account, "serverless-app-sa")
      )
      error_message = "Act-as on the secret-backup accounts is only for the official apply identity."
    }
  }
}

resource "google_service_account_iam_member" "secret_backup_scheduler_apply_act_as" {
  service_account_id = "projects/${var.project_id}/serviceAccounts/${local.secret_backup_scheduler_email}"
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.terraform_apply_service_account}"

  depends_on = [google_service_account.secret_backup_scheduler]

  lifecycle {
    precondition {
      condition = (
        local.terraform_apply_service_account == "fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com"
        && !strcontains(local.terraform_apply_service_account, "fyp-secret-backup")
        && !strcontains(local.terraform_apply_service_account, "fyp-terraform-plan")
        && !strcontains(local.terraform_apply_service_account, "serverless-app-sa")
      )
      error_message = "Act-as on the secret-backup accounts is only for the official apply identity."
    }
  }
}

resource "google_cloud_run_v2_job" "secret_backup" {
  name     = "hkparking-secret-backup"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = local.secret_backup_runtime_email
      timeout         = "180s"
      max_retries     = 1

      containers {
        image   = local.secret_backup_image
        command = ["/usr/bin/python3.11"]
        args = [
          "-c",
          "import base64, os; exec(base64.b64decode(os.environ['SCRIPT_B64']), {'__name__': '__main__'})",
        ]

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
        }

        env {
          name  = "PROJECT_ID"
          value = var.project_id
        }
        env {
          name  = "BACKUP_BUCKET"
          value = google_storage_bucket.secret_backups.name
        }
        env {
          name = "SECRET_IDS"
          value = join(",", [
            google_secret_manager_secret.internal_api_key.secret_id,
            google_secret_manager_secret.crowd_ip_hash_secret.secret_id,
          ])
        }
        env {
          name  = "SCRIPT_B64"
          value = filebase64("${path.module}/jobs/secret_backup/backup.py")
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition = (
        strcontains(local.secret_backup_image, "@sha256:")
        && !strcontains(local.secret_backup_image, var.backend_image_digest)
        && !strcontains(local.secret_backup_image, "/hkparking/server")
        && (var.ingestion_image == "" || !strcontains(local.secret_backup_image, var.ingestion_image))
      )
      error_message = "The secret-backup job must not use the serving backend image or the ingest image."
    }
  }

  depends_on = [
    google_storage_bucket_iam_member.secret_backup_creator,
    google_storage_bucket_iam_binding.secret_backup_object_viewer,
    google_secret_manager_secret_iam_member.secret_backup_api_key_accessor,
    google_secret_manager_secret_iam_member.secret_backup_api_key_viewer,
    google_secret_manager_secret_iam_member.secret_backup_crowd_hash_accessor,
    google_secret_manager_secret_iam_member.secret_backup_crowd_hash_viewer,
    google_service_account_iam_member.secret_backup_apply_act_as,
  ]
}

resource "google_cloud_run_v2_job_iam_member" "secret_backup_scheduler" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.secret_backup.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.secret_backup_scheduler_email}"

  depends_on = [google_service_account.secret_backup_scheduler]
}

resource "google_cloud_scheduler_job" "secret_backup" {
  name             = "hkparking-secret-backup"
  description      = "Daily backup of undestroyed Secret Manager versions. Payloads are not logged."
  region           = var.region
  schedule         = "0 2 * * *"
  time_zone        = "Asia/Hong_Kong"
  attempt_deadline = "30s"

  retry_config {
    retry_count = 0
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.secret_backup.name}:run"

    oauth_token {
      service_account_email = local.secret_backup_scheduler_email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [
    google_cloud_run_v2_job_iam_member.secret_backup_scheduler,
    google_service_account_iam_member.secret_backup_scheduler_apply_act_as,
  ]
}
