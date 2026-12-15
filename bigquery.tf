# BigQuery cold-path dataset, least-privilege IAM, and daily-partitioned history tables.
# Does not enable new APIs in variables.tf (BigQuery API is already enabled live).

resource "google_bigquery_dataset" "history" {
  project                    = var.project_id
  dataset_id                 = "hkparking_history"
  friendly_name              = "HK Parking History"
  description                = "Cold-path partitioned BigQuery tables for occupancy history, context snapshots, and de-identified report tags."
  location                   = var.region
  delete_contents_on_destroy = false
}

resource "google_bigquery_dataset_iam_member" "history_app_editor" {
  project    = var.project_id
  dataset_id = google_bigquery_dataset.history.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_bigquery_dataset_iam_member" "history_ingestion_editor" {
  count      = var.ingestion_enabled ? 1 : 0
  project    = var.project_id
  dataset_id = google_bigquery_dataset.history.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.ingestion[0].email}"
}

resource "google_project_iam_member" "history_ingestion_job_user" {
  count   = var.ingestion_enabled ? 1 : 0
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.ingestion[0].email}"
}

resource "google_bigquery_table" "grid_occupancy_history" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.history.dataset_id
  table_id            = "grid_occupancy_history"
  deletion_protection = true
  clustering          = ["region", "grid_id"]

  time_partitioning {
    type  = "DAY"
    field = "snapshot_date"
  }

  schema = jsonencode([
    {
      name        = "snapshot_date"
      type        = "DATE"
      mode        = "REQUIRED"
      description = "日期（香港）（單位：日期）— 記錄所屬嘅香港日期；分區欄"
    },
    {
      name        = "slot_start"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "記錄時段開始（單位：時間（香港時間顯示））— 取樣時段開始（07:30–09:30／17:30–20:00 每5分鐘；01:00–06:00 每60分鐘；其餘每15分鐘）"
    },
    {
      name        = "slot_interval_minutes"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "時段長度（單位：分鐘）— 今次取樣時段長度"
    },
    {
      name        = "record_type"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "記錄類型（單位：代碼）— PERIODIC＝定時取樣（暫時只有呢種）"
    },
    {
      name        = "region"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "資料區（單位：代碼）— 例如 HK_TD＝運輸署停車場；HK_TD_METERS＝運輸署咪錶"
    },
    {
      name        = "source"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "資料來源（單位：代碼）— 例如 TD_DATA_GOV_HK"
    },
    {
      name        = "grid_id"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "地點編號（單位：原始編號）— 停車場＝運輸署 park_id；咪錶＝本系統按街段組合嘅編號"
    },
    {
      name        = "name"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "地點名稱（單位：文字）— 來源提供嘅名稱（停車場 name_tc；咪錶＝街道＋路段）"
    },
    {
      name        = "entity_type"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "地點類型（單位：代碼）— CARPARK＝停車場；METER_GRID＝咪錶組"
    },
    {
      name        = "vacant_count"
      type        = "INTEGER"
      mode        = "NULLABLE"
      description = "空位數（單位：個車位）— 來源有實數先有值；空白＝唔知，唔係 0；0＝來源話冇位"
    },
    {
      name        = "vacancy_status"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "空位資料狀態（單位：代碼）— 見字典：COUNT／NO_COUNT／SOURCE_STALE／CLOSED／NOT_FOR_USE／UNKNOWN"
    },
    {
      name        = "vacancy_reason"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "狀態細節（單位：代碼）— 見字典，例如 A_COUNT、B_FLAG_NO_COUNT"
    },
    {
      name        = "is_open"
      type        = "BOOLEAN"
      mode        = "REQUIRED"
      description = "開放中（單位：是／否）— 來源話關閉＝否；咪錶未計營業時間（一律當開放）"
    },
    {
      name        = "source_status"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "來源整體狀態（單位：代碼）— ok＝正常；degraded＝來源有問題或過細"
    },
    {
      name        = "source_snapshot_ts"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "來源發佈時間（整批）（單位：時間）— 政府數據嗰批嘅發佈時間（唔係我哋抓取時間）"
    },
    {
      name        = "record_source_updated_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "來源更新時間（呢個地點）（單位：時間）— 政府數據入面呢個地點自己嘅更新時間"
    },
    {
      name        = "record_source_age_seconds"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "資料年齡（呢個地點）（單位：秒）— 記錄當刻距離呢個地點更新時間"
    },
    {
      name        = "snapshot_source_age_seconds"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "資料年齡（整批）（單位：秒）— 記錄當刻距離整批發佈時間"
    },
    {
      name        = "checked_at"
      type        = "TIMESTAMP"
      mode        = "NULLABLE"
      description = "最後成功檢查來源（單位：時間）— 我哋最後一次成功問過政府（有冇新資料都計）"
    },
    {
      name        = "processed_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "系統整理時間（單位：時間）— 即時快照整理好嘅時間"
    },
    {
      name        = "captured_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "歷史記錄時間（單位：時間）— 歷史記錄讀取快照嘅時間"
    },
  ])
}

resource "google_bigquery_table" "context_history" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.history.dataset_id
  table_id            = "context_history"
  deletion_protection = true
  clustering          = ["polling_mode", "hko_weather_status"]

  time_partitioning {
    type  = "DAY"
    field = "snapshot_date"
  }

  schema = jsonencode([
    {
      name        = "snapshot_date"
      type        = "DATE"
      mode        = "REQUIRED"
      description = "HKT date of the sampling slot (partition column)"
    },
    {
      name        = "slot_start"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "Start timestamp of the sampling slot"
    },
    {
      name        = "slot_interval_minutes"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "Sampling slot interval length in minutes"
    },
    {
      name        = "captured_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "UTC timestamp when the context snapshot was captured"
    },
    {
      name        = "is_holiday"
      type        = "BOOLEAN"
      mode        = "NULLABLE"
      description = "HK public holiday flag; NULL when hk_holidays_status != OK"
    },
    {
      name        = "hk_holidays_status"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Method B source status for hk_holidays (OK/STALE/UNAVAILABLE)"
    },
    {
      name        = "is_raining"
      type        = "BOOLEAN"
      mode        = "NULLABLE"
      description = "HKO rain flag; NULL when hko_weather_status != OK"
    },
    {
      name        = "active_warnings"
      type        = "STRING"
      mode        = "REPEATED"
      description = "Active HKO weather warning codes; empty when unavailable"
    },
    {
      name        = "max_rainfall_mm"
      type        = "FLOAT"
      mode        = "NULLABLE"
      description = "Maximum regional rainfall mm; NULL when hko_weather_status != OK"
    },
    {
      name        = "hko_weather_status"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Method B source status for hko_weather (OK/STALE/UNAVAILABLE)"
    },
    {
      name        = "active_incident_count"
      type        = "INTEGER"
      mode        = "NULLABLE"
      description = "TD special traffic incident count; NULL when status != OK"
    },
    {
      name        = "active_incident_ids"
      type        = "STRING"
      mode        = "REPEATED"
      description = "TD special traffic incident message IDs"
    },
    {
      name        = "td_special_traffic_status"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Method B source status for td_special_traffic"
    },
    {
      name        = "polling_mode"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Adaptive polling mode at capture time (NORMAL/BOOST)"
    },
  ])
}

resource "google_bigquery_table" "report_tags_history" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.history.dataset_id
  table_id            = "report_tags_history"
  deletion_protection = true
  clustering          = ["carpark_id", "source_type"]

  time_partitioning {
    type  = "DAY"
    field = "snapshot_date"
  }

  schema = jsonencode([
    {
      name        = "snapshot_date"
      type        = "DATE"
      mode        = "REQUIRED"
      description = "HKT date of the report event (partition column)"
    },
    {
      name        = "event_ts"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "UTC timestamp when the report was submitted or created"
    },
    {
      name        = "carpark_id"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Carpark identifier"
    },
    {
      name        = "source_type"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Report origin (TRIP_REPORT or CROWD_REPORT)"
    },
    {
      name        = "record_key"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Irreversible salted SHA-256 deduplication key"
    },
    {
      name        = "rating_tag"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Trip report overall rating tag (GOOD/OK/BAD)"
    },
    {
      name        = "perk_status_tag"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Trip report perk status tag (VALID/INVALID/NONE)"
    },
    {
      name        = "issue_tags"
      type        = "STRING"
      mode        = "REPEATED"
      description = "Structured Layer-1 issue tag codes from trip report"
    },
    {
      name        = "crowd_report_type"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Structured crowd report type"
    },
    {
      name        = "independent_source_count"
      type        = "INTEGER"
      mode        = "NULLABLE"
      description = "Deduplicated independent crowd report source count"
    },
  ])
}
