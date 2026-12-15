variable "project_id" {
  type        = string
  description = "Your GCP Project ID"
}

variable "region" {
  type        = string
  description = "GCP Region for resources"
  default     = "asia-east2"
}

variable "backend_image" {
  type        = string
  description = "Full container image URI for server/. Leave null to use the official digest pinned below (backend_image_digest). That pin is not a claim that live Cloud Run already serves it."
  default     = null
}

variable "backend_image_digest" {
  type        = string
  description = "Official pin for hkparking/server in Artifact Registry (tag dest-ea9a7d6, built from main ea9a7d6). Already in the registry. Live Cloud Run is unchanged until a later official apply."
  default     = "sha256:1b95650ea9dc54be528ad4c2beb51f4e479b249d66ef23b75917ed9c4a1bfae7"
}

variable "backend_max_concurrency" {
  type        = number
  description = "Cloud Run max concurrent requests per instance. Live value is 160."
  default     = 160
}

variable "backend_secret_reload_ts" {
  type        = string
  description = "Dummy env value that is bumped to force a new revision after a Secret Manager rotation. Live value as of 2026-11-11."
  default     = "1793859646"
}

variable "backend_snapshot_on_demand_refresh_enabled" {
  type        = string
  description = "Live env SNAPSHOT_ON_DEMAND_REFRESH_ENABLED (string \"true\"/\"false\"). Needs write access on the snapshot bucket - see docs/TERRAFORM_LIVE_SYNC.md."
  default     = "true"
}

variable "backend_capacity_bootstrap_enabled" {
  type        = string
  description = "Live env CAPACITY_BOOTSTRAP_ENABLED (string \"true\"/\"false\")."
  default     = "true"
}

variable "state_snapshot_bucket_name" {
  type        = string
  description = "Globally unique GCS bucket name for versioned parking snapshots."
}

variable "ingestion_enabled" {
  type        = bool
  description = "Create the TD ingestion job and daytime/overnight schedulers. Keep false during the existing-resource import."
  default     = false
}

variable "ingestion_image" {
  type        = string
  description = "Newly built server/ image URI with raw-feed archiving support. Independent of the live backend image."
  default     = ""
  nullable    = false
}

variable "firestore_enable_point_in_time_recovery" {
  type        = bool
  description = "Enable Firestore point-in-time recovery for up to 7 days. Live is DISABLED (verified 2026-11-11), so the default is false; turning it on is a separate team decision with cost."
  default     = false
}

variable "firestore_enable_delete_protection" {
  type        = bool
  description = "Enable Firestore delete protection. Live is DELETE_PROTECTION_DISABLED (verified 2026-11-11), so the default is false; enabling it is a separate team decision."
  default     = false
}

variable "firestore_enable_daily_backups" {
  type        = bool
  description = "Create a daily Firestore backup schedule. No schedule was applied by Terraform (existence live not checked), so the default is false; turning it on is a separate team decision with cost."
  default     = false
}

variable "firestore_backup_retention_days" {
  type        = number
  description = "Number of days to retain scheduled Firestore backups (1-98)."
  default     = 14

  validation {
    condition = (
      var.firestore_backup_retention_days >= 1 &&
      var.firestore_backup_retention_days <= 98 &&
      floor(var.firestore_backup_retention_days) == var.firestore_backup_retention_days
    )
    error_message = "firestore_backup_retention_days must be a whole number from 1 to 98."
  }
}

variable "project_services" {
  type        = list(string)
  description = "Google APIs managed (and imported) by this configuration. Must list ONLY services that are already enabled live, otherwise the import fails or Terraform would enable a new API. Confirm with the read-only command in docs/TERRAFORM_LIVE_SYNC.md."
  default = [
    "serviceusage.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "run.googleapis.com",
    "firestore.googleapis.com",
    "firebaserules.googleapis.com",
    "aiplatform.googleapis.com",
    "cloudscheduler.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
    "compute.googleapis.com",
    "secretmanager.googleapis.com",
    "storage.googleapis.com",
  ]
}

variable "firestore_enable_ttl" {
  type        = bool
  description = "Manage the Firestore TTL policies (field expire_at on active_sessions, virtual_locks, reports). Live policies are ACTIVE (verified 2026-11-11), so the default is true and they are imported."
  default     = true
}

variable "backend_traffic_revision" {
  type        = string
  description = "Git pin for the revision that receives 100% of traffic and the cand tag. A pin-only official apply cuts live traffic after the new revision is Ready, then a recording pull request updates this default. Reading this default is not a live Cloud Run probe."
  default     = "backend-ai-service-00009-tfb"
}

variable "backend_traffic_tag" {
  type        = string
  description = "Traffic tag that exists live on the same revision."
  default     = "cand"
}

variable "context_jobs_image" {
  type        = string
  description = "Digest-pinned server/ image URI for J1 occupancy history capture and context polling Cloud Run jobs."
  default     = "asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server@sha256:84ad1fb739cf65cf175eca75be6c94e27b07cff99b2a79bf4a6279646170c5e5"
  nullable    = false
}
