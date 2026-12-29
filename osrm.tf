# osrm.tf — Self-hosted Hong Kong OSRM on Cloud Run (isolated, enabled with dedicated osrm-hk-sa).
#
# Rollout steps (after this PR merges):
#   1. Run .github/workflows/build-osrm-hk.yml to build, pass the HK golden route
#      gate, push the verified image to Artifact Registry (hkparking/osrm-hk),
#      and deploy osrm-hk-service with --no-allow-unauthenticated.
#   2. Set osrm_enabled = true (and optionally osrm_image = "<digest>") when
#      bringing osrm-hk-service under Terraform management so roles/run.invoker
#      is granted strictly to backend-ai-service's runtime service account
#      (serverless-app-sa).
#   3. Wire OSRM_BASE_URL (from output.osrm_service_url) and OSRM_ENABLED=true
#      on backend-ai-service only after verifying live routes with:
#        python3 tools/osrm/verify_hk_routes.py --url "$OSRM_URL" --use-gcloud-token
#
# Security: osrm-hk-service MUST NOT grant roles/run.invoker to allUsers.

variable "osrm_enabled" {
  type        = bool
  description = "Manage private Cloud Run service osrm-hk-service, its dedicated runtime SA, deploy/apply actAs bindings, and backend invoker IAM binding. Enabled now that the verified hkparking/osrm-hk:latest image exists in Artifact Registry."
  default     = true
}

variable "osrm_image" {
  type        = string
  description = "Optional pinned container image URI (prefer @sha256: digest) for hkparking/osrm-hk. When empty, defaults to :latest in the project Artifact Registry."
  default     = ""
  nullable    = false
}

variable "osrm_memory" {
  type        = string
  description = "Memory limit for osrm-hk-service (2Gi gives comfortable headroom for the HK MLD graph)."
  default     = "2Gi"
}

variable "osrm_max_instances" {
  type        = number
  description = "Maximum Cloud Run instance count for osrm-hk-service."
  default     = 2
}

locals {
  osrm_image = length(trimspace(var.osrm_image)) > 0 ? trimspace(var.osrm_image) : "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.api.repository_id}/osrm-hk:latest"
}

resource "google_service_account" "osrm_sa" {
  count        = var.osrm_enabled ? 1 : 0
  account_id   = "osrm-hk-sa"
  display_name = "Runtime Service Account for private HK OSRM Cloud Run service"

  depends_on = [google_project_service.required_apis]
}

# Least-privilege deploy actAs: allow the CI deploy SA (build-osrm-hk.yml) to
# attach osrm-hk-sa when rolling new Cloud Run revisions without touching the
# default Compute Engine service account.
resource "google_service_account_iam_member" "osrm_deploy_act_as" {
  count              = var.osrm_enabled ? 1 : 0
  service_account_id = google_service_account.osrm_sa[0].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:fyp-backend-deploy@${var.project_id}.iam.gserviceaccount.com"
}

# Least-privilege Terraform apply actAs: allow the official Terraform apply SA
# (apply.yml) to attach osrm-hk-sa when creating or updating osrm-hk-service
# (mirrors secret_backup.tf, since fyp-terraform-apply has no project-wide actAs).
resource "google_service_account_iam_member" "osrm_apply_act_as" {
  count              = var.osrm_enabled ? 1 : 0
  service_account_id = google_service_account.osrm_sa[0].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.terraform_apply_service_account}"
}

resource "google_cloud_run_v2_service" "osrm_hk" {
  count    = var.osrm_enabled ? 1 : 0
  name     = "osrm-hk-service"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account                  = google_service_account.osrm_sa[0].email
    max_instance_request_concurrency = 80
    timeout                          = "30s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.osrm_max_instances
    }

    containers {
      image = local.osrm_image

      ports {
        container_port = 8080
      }

      resources {
        cpu_idle = true
        limits = {
          cpu    = "1"
          memory = var.osrm_memory
        }
      }

      startup_probe {
        initial_delay_seconds = 1
        timeout_seconds       = 3
        period_seconds        = 3
        failure_threshold     = 20

        tcp_socket {
          port = 8080
        }
      }
    }
  }

  # Monthly image builds and deployments are managed by .github/workflows/build-osrm-hk.yml,
  # keeping Terraform plan/drift decoupled from routine OSM refreshes (matching cloud_run.tf).
  lifecycle {
    ignore_changes = [
      client,
      client_version,
      template[0].labels,
      template[0].annotations,
      template[0].execution_environment,
      template[0].revision,
      template[0].containers[0].image,
      traffic,
    ]
  }

  depends_on = [
    google_project_service.required_apis,
    google_service_account_iam_member.osrm_apply_act_as,
  ]
}

# Least-privilege IAM: grant run.invoker STRICTLY to backend-ai-service's runtime SA.
# Public access (allUsers) is strictly forbidden.
resource "google_cloud_run_v2_service_iam_member" "osrm_backend_invoker" {
  count    = var.osrm_enabled ? 1 : 0
  project  = var.project_id
  name     = google_cloud_run_v2_service.osrm_hk[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.app_sa.email}"
}

output "osrm_service_url" {
  value       = var.osrm_enabled ? google_cloud_run_v2_service.osrm_hk[0].uri : null
  description = "Private HTTPS URL for osrm-hk-service (requires IAM run.invoker identity token)."
}

output "osrm_backend_env_vars" {
  value = {
    OSRM_BASE_URL = var.osrm_enabled ? google_cloud_run_v2_service.osrm_hk[0].uri : ""
    OSRM_ENABLED  = "false"
  }
  description = "Reference backend-ai-service env vars. Keep OSRM_ENABLED=false until live golden route verification succeeds."
}
