"""Unit tests for the secret-backup job. Uses fake HTTP only; no GCP calls."""

import base64
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import unittest
import urllib.parse
from datetime import datetime, timezone
from io import StringIO
from unittest.mock import patch

import backup

SENTINEL_API = b"SENTINEL_PAYLOAD_DO_NOT_LOG_API_9f3c"
SENTINEL_CROWD = b"SENTINEL_PAYLOAD_DO_NOT_LOG_CROWD_9f3c"
TOKEN = "TEST_TOKEN_DO_NOT_LOG"
PROJECT = "total-velocity-507606-q2"
# Official project number. List responses use this in version resource names.
PROJECT_NUMBER = "883749621896"
BUCKET = "total-velocity-507606-q2-secret-backups"
API_SECRET = "hkparking-internal-api-key"
CROWD_SECRET = "hkparking-crowd-ip-hash-secret"
NOW = datetime(2026, 11, 28, 18, 0, 0, tzinfo=timezone.utc)
STAMP = "20261129T020000+0800"


def _crc_uint32(payload: bytes) -> int:
    return backup._crc32c(payload) & 0xFFFFFFFF


def _crc_decimal(payload: bytes) -> str:
    return str(_crc_uint32(payload))


def _crc_b64(payload: bytes) -> str:
    return base64.b64encode(_crc_uint32(payload).to_bytes(4, "big")).decode("ascii")


def _access_json(payload: bytes, *, crc: object | None = None) -> bytes:
    body = {
        "payload": {
            "data": base64.b64encode(payload).decode("ascii"),
            "dataCrc32c": _crc_decimal(payload) if crc is None else crc,
        }
    }
    return json.dumps(body).encode("utf-8")


def _upload_json(payload: bytes, *, size: int | None = None, md5: str | None = None) -> bytes:
    digest = md5 if md5 is not None else base64.b64encode(hashlib.md5(payload).digest()).decode("ascii")
    return json.dumps({"size": str(len(payload) if size is None else size), "md5Hash": digest}).encode("utf-8")


def _version(secret: str, version_id: str, state: str, project: str = PROJECT) -> dict:
    return {
        "name": f"projects/{project}/secrets/{secret}/versions/{version_id}",
        "state": state,
    }


class FakeHttp:
    def __init__(
        self,
        pages: dict[str, list[list[dict]]],
        *,
        access_status: int = 200,
        access_body: bytes | None = None,
        crc_as_number: bool = False,
    ):
        self.pages = pages
        self.access_status = access_status
        self.access_body = access_body
        self.crc_as_number = crc_as_number
        self.calls: list[tuple] = []
        self.payloads = {
            API_SECRET: SENTINEL_API,
            CROWD_SECRET: SENTINEL_CROWD,
        }

    def __call__(self, method, url, token, body, headers):
        self.calls.append((method, url, token, body, headers))
        if url.endswith(":access"):
            if self.access_status != 200:
                return self.access_status, self.access_body if self.access_body is not None else SENTINEL_API
            secret = API_SECRET if API_SECRET in url else CROWD_SECRET
            payload = self.payloads[secret]
            if self.crc_as_number:
                return 200, _access_json(payload, crc=_crc_uint32(payload))
            return 200, _access_json(payload)
        if url.startswith("https://storage.googleapis.com/upload/"):
            return 200, _upload_json(body)
        if "/versions?" in url:
            secret = API_SECRET if API_SECRET in url else CROWD_SECRET
            parsed = urllib.parse.urlsplit(url)
            query = urllib.parse.parse_qs(parsed.query)
            page_token = (query.get("pageToken") or ["0"])[0]
            index = int(page_token)
            pages = self.pages[secret]
            payload = {"versions": pages[index]}
            if index + 1 < len(pages):
                payload["nextPageToken"] = str(index + 1)
            return 200, json.dumps(payload).encode("utf-8")
        raise AssertionError(url)


def _pages() -> dict[str, list[list[dict]]]:
    return {
        API_SECRET: [
            [_version(API_SECRET, "2", "ENABLED"), _version(API_SECRET, "3", "DESTROYED")],
            [_version(API_SECRET, "1", "DISABLED")],
        ],
        CROWD_SECRET: [
            [_version(CROWD_SECRET, "2", "ENABLED"), _version(CROWD_SECRET, "1", "DISABLED")],
        ],
    }


def _run(http: FakeHttp, **kwargs):
    stdout = StringIO()
    with patch("sys.stdout", stdout):
        failures = backup.backup_versions(
            project=PROJECT,
            bucket=BUCKET,
            secrets=[API_SECRET, CROWD_SECRET],
            http=http,
            token=TOKEN,
            now=NOW,
        )
    return failures, stdout.getvalue()


class BackupTests(unittest.TestCase):
    def test_crc32c_known_vector(self):
        self.assertEqual(backup._crc32c(b"123456789"), 0xE3069283)
        parsed = json.loads(_access_json(b"123456789", crc="3808858755"))
        self.assertEqual(parsed["payload"]["dataCrc32c"], "3808858755")
        self.assertEqual(int(parsed["payload"]["dataCrc32c"]), 0xE3069283)
        self.assertEqual(backup._payload_from_access(parsed), b"123456789")

    def test_int64_decimal_and_json_number_checksums_succeed(self):
        decimal = json.loads(_access_json(SENTINEL_API))
        self.assertIsInstance(decimal["payload"]["dataCrc32c"], str)
        self.assertEqual(decimal["payload"]["dataCrc32c"], _crc_decimal(SENTINEL_API))
        self.assertNotIn("=", decimal["payload"]["dataCrc32c"])
        self.assertEqual(backup._payload_from_access(decimal), SENTINEL_API)

        number = json.loads(_access_json(SENTINEL_API, crc=_crc_uint32(SENTINEL_API)))
        self.assertIsInstance(number["payload"]["dataCrc32c"], int)
        self.assertEqual(backup._payload_from_access(number), SENTINEL_API)

        http = FakeHttp(_pages(), crc_as_number=True)
        failures, logs = _run(http)
        self.assertEqual(failures, [])
        self.assertIn(f"backup ok secret={API_SECRET} version=2 state=ENABLED", logs)
        self._assert_logs_are_safe(logs, http)

    def test_copies_enabled_versions_and_skips_disabled_and_destroyed(self):
        http = FakeHttp(_pages())
        failures, logs = _run(http)
        self.assertEqual(failures, [])
        uploaded = [call for call in http.calls if call[0] == "POST"]
        self.assertEqual(len(uploaded), 2)
        names = []
        for method, url, token, body, headers in uploaded:
            self.assertEqual(token, TOKEN)
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            name = query["name"][0]
            names.append(name)
            if name.startswith(API_SECRET + "/"):
                self.assertEqual(body, SENTINEL_API)
            else:
                self.assertEqual(body, SENTINEL_CROWD)
            self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(
            names,
            [
                f"{API_SECRET}/2/{STAMP}",
                f"{CROWD_SECRET}/2/{STAMP}",
            ],
        )
        access_urls = [call[1] for call in http.calls if call[1].endswith(":access")]
        self.assertEqual(
            access_urls,
            [
                f"{backup.SECRET_API}/projects/{PROJECT}/secrets/{API_SECRET}/versions/2:access",
                f"{backup.SECRET_API}/projects/{PROJECT}/secrets/{CROWD_SECRET}/versions/2:access",
            ],
        )
        self.assertFalse(
            any(":enable" in call[1] or ":disable" in call[1] or ":destroy" in call[1] for call in http.calls)
        )
        for secret in (API_SECRET, CROWD_SECRET):
            self.assertIn(
                f"backup skipped secret={secret} version=1 state=DISABLED because it is not accessible",
                logs,
            )
        self.assertNotIn("version=3", logs)
        self.assertIn(f"bytes={len(SENTINEL_API)}", logs)
        self._assert_logs_are_safe(logs, http)

    def test_access_error_body_is_not_logged(self):
        http = FakeHttp(_pages(), access_status=403, access_body=SENTINEL_API)
        failures, logs = _run(http)
        self.assertEqual(len(failures), 2)
        self.assertTrue(all("http=403" in item for item in failures))
        access_urls = [call[1] for call in http.calls if call[1].endswith(":access")]
        self.assertEqual(len(access_urls), 2)
        self.assertFalse(any("/versions/1:access" in url for url in access_urls))
        self.assertIn("state=DISABLED because it is not accessible", logs)
        self._assert_logs_are_safe(logs + "\n".join(failures), http)
        self.assertEqual([call for call in http.calls if call[0] == "POST"], [])

    def test_checksum_mismatch_does_not_log_payload(self):
        wrong = str((_crc_uint32(SENTINEL_API) + 1) & 0xFFFFFFFF)
        inner = FakeHttp({API_SECRET: [[_version(API_SECRET, "2", "ENABLED")]], CROWD_SECRET: [[]]})

        def access_bad(method, url, token, body, headers):
            if url.endswith(":access"):
                inner.calls.append((method, url, token, body, headers))
                return 200, _access_json(SENTINEL_API, crc=wrong)
            return inner(method, url, token, body, headers)

        failures, logs = _run(access_bad)
        self.assertTrue(any("checksum mismatch" in item for item in failures))
        combined = logs + "\n".join(failures)
        self.assertNotIn(wrong, combined)
        self.assertNotIn(_crc_decimal(SENTINEL_API), combined)
        self._assert_logs_are_safe(combined, inner)

    def test_bad_checksum_forms_fail_closed_without_leaking(self):
        payload_b64 = base64.b64encode(SENTINEL_API).decode("ascii")
        legacy = _crc_b64(SENTINEL_API)
        cases = [
            ("missing", {"payload": {"data": payload_b64}}, "missing checksum"),
            ("empty", {"payload": {"data": payload_b64, "dataCrc32c": ""}}, "missing checksum"),
            ("legacy-base64", {"payload": {"data": payload_b64, "dataCrc32c": legacy}}, "checksum invalid"),
            ("out-of-range", {"payload": {"data": payload_b64, "dataCrc32c": "4294967296"}}, "checksum invalid"),
            ("negative-string", {"payload": {"data": payload_b64, "dataCrc32c": "-1"}}, "checksum invalid"),
            ("float-string", {"payload": {"data": payload_b64, "dataCrc32c": "1.5"}}, "checksum invalid"),
            ("bool", {"payload": {"data": payload_b64, "dataCrc32c": True}}, "checksum invalid"),
            ("float", {"payload": {"data": payload_b64, "dataCrc32c": 1.5}}, "checksum invalid"),
            ("negative-number", {"payload": {"data": payload_b64, "dataCrc32c": -1}}, "checksum invalid"),
            ("too-big-number", {"payload": {"data": payload_b64, "dataCrc32c": 2**32}}, "checksum invalid"),
        ]
        for label, body, expected in cases:
            with self.subTest(label=label):
                with self.assertRaises(backup.BackupError) as caught:
                    backup._payload_from_access(body)
                text = str(caught.exception)
                self.assertIn(expected, text)
                self.assertNotIn(SENTINEL_API.decode(), text)
                self.assertNotIn(payload_b64, text)
                self.assertNotIn(legacy, text)
                self.assertNotIn("4294967296", text)

    def test_all_disabled_versions_fail_closed(self):
        pages = {
            API_SECRET: [[
                _version(API_SECRET, "1", "DISABLED"),
                _version(API_SECRET, "3", "DESTROYED"),
            ]],
            CROWD_SECRET: [[
                _version(CROWD_SECRET, "2", "DISABLED"),
                _version(CROWD_SECRET, "1", "DISABLED"),
            ]],
        }
        http = FakeHttp(pages)
        failures, logs = _run(http)
        self.assertEqual(
            failures,
            [
                f"no enabled versions secret={API_SECRET}",
                f"no enabled versions secret={CROWD_SECRET}",
            ],
        )
        self.assertFalse(any(call[1].endswith(":access") for call in http.calls))
        self.assertFalse(any(call[0] == "POST" for call in http.calls))
        self.assertFalse(any(":enable" in call[1] for call in http.calls))
        self.assertIn(
            f"backup skipped secret={API_SECRET} version=1 state=DISABLED because it is not accessible",
            logs,
        )
        self.assertIn(
            f"backup skipped secret={CROWD_SECRET} version=2 state=DISABLED because it is not accessible",
            logs,
        )
        self.assertIn(
            f"backup skipped secret={CROWD_SECRET} version=1 state=DISABLED because it is not accessible",
            logs,
        )
        self.assertNotIn("version=3", logs)
        self.assertNotIn("backup ok", logs)
        self._assert_logs_are_safe(logs + "\n".join(failures), http)

        stdout = StringIO()
        env = {
            "PROJECT_ID": PROJECT,
            "BACKUP_BUCKET": BUCKET,
            "SECRET_IDS": f"{API_SECRET},{CROWD_SECRET}",
        }
        with patch("sys.stdout", stdout):
            code = backup.main(environ=env, http=FakeHttp(pages), token=TOKEN, now=NOW)
        self.assertEqual(code, 1)
        self.assertIn("no enabled versions", stdout.getvalue())
        self.assertNotIn(SENTINEL_API.decode(), stdout.getvalue())

    def test_size_mismatch_does_not_log_payload(self):
        inner = FakeHttp(_pages())

        def upload_bad(method, url, token, body, headers):
            if url.startswith("https://storage.googleapis.com/upload/"):
                inner.calls.append((method, url, token, body, headers))
                return 200, _upload_json(body, size=1)
            return inner(method, url, token, body, headers)

        failures, logs = _run(upload_bad)
        self.assertTrue(any("size mismatch" in item for item in failures))
        self._assert_logs_are_safe(logs + "\n".join(failures), inner)

    def test_no_undestroyed_versions_fails(self):
        pages = {API_SECRET: [[_version(API_SECRET, "1", "DESTROYED")]], CROWD_SECRET: [[]]}
        http = FakeHttp(pages)
        failures, logs = _run(http)
        self.assertEqual(len(failures), 2)
        self.assertIn("no undestroyed versions", logs)
        self.assertFalse(any(call[1].endswith(":access") for call in http.calls))

    def test_unexpected_state_fails_closed(self):
        http = FakeHttp({API_SECRET: [[_version(API_SECRET, "2", "UNKNOWN")]], CROWD_SECRET: [[]]})
        failures, logs = _run(http)
        self.assertTrue(any("unexpected version state" in item for item in failures))
        self.assertNotIn(SENTINEL_API.decode(), logs)

    def test_accepts_project_id_and_project_number_version_names(self):
        for project_segment in (PROJECT, PROJECT_NUMBER):
            with self.subTest(project=project_segment):
                pages = {
                    API_SECRET: [[
                        _version(API_SECRET, "2", "ENABLED", project_segment),
                        _version(API_SECRET, "1", "DISABLED", project_segment),
                        _version(API_SECRET, "3", "DESTROYED", project_segment),
                    ]],
                    CROWD_SECRET: [[
                        _version(CROWD_SECRET, "2", "ENABLED", project_segment),
                        _version(CROWD_SECRET, "1", "DISABLED", project_segment),
                    ]],
                }
                http = FakeHttp(pages)
                failures, logs = _run(http)
                self.assertEqual(failures, [])
                access_urls = [call[1] for call in http.calls if call[1].endswith(":access")]
                self.assertEqual(
                    access_urls,
                    [
                        f"{backup.SECRET_API}/projects/{PROJECT}/secrets/{API_SECRET}/versions/2:access",
                        f"{backup.SECRET_API}/projects/{PROJECT}/secrets/{CROWD_SECRET}/versions/2:access",
                    ],
                )
                names = []
                for call in http.calls:
                    if call[0] != "POST":
                        continue
                    query = urllib.parse.parse_qs(urllib.parse.urlsplit(call[1]).query)
                    names.append(query["name"][0])
                self.assertEqual(
                    names,
                    [
                        f"{API_SECRET}/2/{STAMP}",
                        f"{CROWD_SECRET}/2/{STAMP}",
                    ],
                )
                self.assertIn(
                    f"backup skipped secret={API_SECRET} version=1 state=DISABLED because it is not accessible",
                    logs,
                )
                self.assertIn(
                    f"backup skipped secret={CROWD_SECRET} version=1 state=DISABLED because it is not accessible",
                    logs,
                )
                list_urls = [call[1] for call in http.calls if "/versions?" in call[1]]
                self.assertTrue(list_urls)
                for url in list_urls:
                    self.assertIn(f"/projects/{PROJECT}/secrets/", url)
                    self.assertNotIn(PROJECT_NUMBER, url)
                self.assertNotIn(PROJECT_NUMBER, logs)
                self.assertNotIn("projects/", logs)
                self._assert_logs_are_safe(logs, http)

    def test_skips_destroyed_alias_and_copies_numeric_version(self):
        pages = {
            API_SECRET: [[
                {
                    "name": f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/latest",
                    "state": "DESTROYED",
                },
                _version(API_SECRET, "2", "ENABLED", PROJECT_NUMBER),
            ]],
            CROWD_SECRET: [[_version(CROWD_SECRET, "1", "DISABLED")]],
        }
        http = FakeHttp(pages)
        failures, logs = _run(http)
        self.assertEqual(failures, [f"no enabled versions secret={CROWD_SECRET}"])
        access_urls = [call[1] for call in http.calls if call[1].endswith(":access")]
        self.assertEqual(
            access_urls,
            [
                f"{backup.SECRET_API}/projects/{PROJECT}/secrets/{API_SECRET}/versions/2:access",
            ],
        )
        self.assertIn(
            f"backup ok secret={API_SECRET} version=2 state=ENABLED object={API_SECRET}/2/{STAMP}",
            logs,
        )
        self.assertIn(
            f"backup skipped secret={CROWD_SECRET} version=1 state=DISABLED because it is not accessible",
            logs,
        )
        self.assertNotIn("latest", logs)
        self._assert_logs_are_safe(logs, http)

    def test_rejects_unsafe_version_names(self):
        names = [
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/latest",
            f"projects/{PROJECT}/secrets/{API_SECRET}/versions/latest",
            f"projects/{PROJECT_NUMBER}/secrets/{CROWD_SECRET}/versions/1",
            f"projects/other-project/secrets/{API_SECRET}/versions/2",
            f"projects/{PROJECT}-evil/secrets/{API_SECRET}/versions/2",
            f"projects/{PROJECT_NUMBER}extra/secrets/{API_SECRET}/versions/2",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/2/extra",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/../{CROWD_SECRET}/versions/1",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/2/../1",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/../{CROWD_SECRET}/versions/1",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/2%2F..%2F1",
            f"projects/{PROJECT_NUMBER}/secrets/{API_SECRET}/versions/2\n",
            "2",
        ]
        for name in names:
            with self.subTest(name=name):
                http = FakeHttp({
                    API_SECRET: [[{"name": name, "state": "ENABLED"}]],
                    CROWD_SECRET: [[]],
                })
                failures, logs = _run(http)
                self.assertTrue(any("unexpected version id" in item and API_SECRET in item for item in failures))
                self.assertFalse(any(call[1].endswith(":access") for call in http.calls))
                self.assertNotIn(name, logs)
                self.assertNotIn(name, "\n".join(failures))
                self._assert_logs_are_safe(logs + "\n".join(failures), http)

    def test_main_missing_env(self):
        stdout = StringIO()
        with patch("sys.stdout", stdout):
            code = backup.main(environ={}, http=FakeHttp(_pages()), token=TOKEN, now=NOW)
        self.assertEqual(code, 2)
        self.assertIn("missing PROJECT_ID", stdout.getvalue())

    def test_main_success_and_unexpected_error_hides_message(self):
        http = FakeHttp(_pages())
        stdout = StringIO()
        env = {
            "PROJECT_ID": PROJECT,
            "BACKUP_BUCKET": BUCKET,
            "SECRET_IDS": f"{API_SECRET},{CROWD_SECRET}",
        }
        with patch("sys.stdout", stdout):
            code = backup.main(environ=env, http=http, token=TOKEN, now=NOW)
        self.assertEqual(code, 0)
        self._assert_logs_are_safe(stdout.getvalue(), http)

        def explode(method, url, token, body, headers):
            raise RuntimeError(SENTINEL_API.decode())

        stdout = StringIO()
        with patch("sys.stdout", stdout):
            code = backup.main(environ=env, http=explode, token=TOKEN, now=NOW)
        self.assertEqual(code, 1)
        text = stdout.getvalue()
        self.assertIn("type=RuntimeError", text)
        self.assertNotIn(SENTINEL_API.decode(), text)
        self.assertNotIn("DO_NOT_LOG", text)

    def test_wrapper_exec_missing_env(self):
        raw = pathlib.Path(__file__).with_name("backup.py").read_bytes()
        env = os.environ.copy()
        for key in ("PROJECT_ID", "BACKUP_BUCKET", "SECRET_IDS"):
            env.pop(key, None)
        env["SCRIPT_B64"] = base64.b64encode(raw).decode("ascii")
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import base64, os; exec(base64.b64decode(os.environ['SCRIPT_B64']), {'__name__': '__main__'})",
            ],
            cwd=pathlib.Path(__file__).parent,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing PROJECT_ID", proc.stdout)
        self.assertNotIn("SENTINEL", proc.stdout + proc.stderr)

    def test_source_and_terraform_do_not_embed_payloads_or_broad_iam(self):
        source = pathlib.Path(__file__).with_name("backup.py").read_text(encoding="utf-8")
        encoded = base64.b64encode(source.encode("utf-8"))
        self.assertLess(len(encoded), 32768)
        self.assertNotIn("subprocess", source)
        self.assertNotIn("os.system", source)
        self.assertNotIn("SENTINEL", source)
        self.assertNotIn("versions access", source)
        self.assertNotIn(":enable", source)
        self.assertNotIn(":disable", source)
        self.assertNotIn(":destroy", source)
        terraform = pathlib.Path(__file__).resolve().parents[2].joinpath("secret_backup.tf").read_text(encoding="utf-8")
        self.assertIn(BUCKET, terraform)
        self.assertIn("roles/storage.objectCreator", terraform)
        self.assertIn("roles/storage.objectViewer", terraform)
        self.assertIn("user:chowenochcyn@gmail.com", terraform)
        self.assertIn("user:goo123123jimmy@gmail.com", terraform)
        self.assertIn('resource "google_storage_bucket_iam_binding"', terraform)
        self.assertIn('resource "google_storage_bucket_iam_member"', terraform)
        self.assertNotIn('resource "google_storage_bucket_iam_policy"', terraform)
        self.assertIn("from = google_storage_bucket_iam_policy.secret_backups", terraform)
        self.assertIn("destroy = false", terraform)
        self.assertIn("roles/secretmanager.secretAccessor", terraform)
        self.assertIn("roles/secretmanager.viewer", terraform)
        self.assertIn("roles/iam.serviceAccountUser", terraform)
        viewer = terraform.split('resource "google_storage_bucket_iam_binding"', 1)[1].split("\nremoved {", 1)[0]
        self.assertIn("roles/storage.objectViewer", viewer)
        self.assertNotIn("serviceAccount:", viewer)
        self.assertNotIn("roles/owner", viewer)
        self.assertNotIn("roles/editor", viewer)
        self.assertNotIn("roles/viewer", viewer)
        self.assertNotIn("roles/storage.objectAdmin", terraform)
        self.assertNotIn("roles/storage.objectUser", terraform)
        self.assertNotIn("roles/storage.admin", terraform)
        self.assertNotIn("roles/iam.serviceAccountTokenCreator", terraform)
        self.assertNotIn("projectViewer", terraform)
        self.assertNotIn("allUsers", terraform)
        self.assertNotIn("secretmanager.versions.access", terraform)
        self.assertNotIn("fyp-terraform-plan@", terraform)
        self.assertNotIn("serverless-app-sa@", terraform)
        self.assertNotIn("retention_policy", terraform)
        self.assertNotIn("backend-ai-service", terraform)
        self.assertNotIn("sha256:578bba8d45a04cef4f8e4825e42815e0ce7eeeb004264728aff6d30b79102292", terraform)
        self.assertIn("fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com", terraform)
        iam_blocks = [
            block
            for block in terraform.split('resource "')[1:]
            if block.startswith("google_service_account_iam_member")
        ]
        self.assertGreaterEqual(len(iam_blocks), 2)
        for block in iam_blocks:
            self.assertIn("roles/iam.serviceAccountUser", block)
            self.assertNotIn("secretAccessor", block)
            self.assertNotIn("roles/storage", block)

    def test_rejects_unexpected_hosts(self):
        with self.assertRaises(backup.BackupError):
            backup._check_url("https://evil.example/secret")

    def _assert_logs_are_safe(self, logs: str, http: FakeHttp):
        banned = [
            SENTINEL_API.decode(),
            SENTINEL_CROWD.decode(),
            base64.b64encode(SENTINEL_API).decode(),
            base64.b64encode(SENTINEL_CROWD).decode(),
            TOKEN,
            _crc_b64(SENTINEL_API),
            _crc_decimal(SENTINEL_API),
            _crc_decimal(SENTINEL_CROWD),
            base64.b64encode(hashlib.md5(SENTINEL_API).digest()).decode(),
        ]
        for item in banned:
            self.assertNotIn(item, logs)
        for call in http.calls:
            if call[3]:
                self.assertNotIn(call[3].decode("utf-8", "replace"), logs)


if __name__ == "__main__":
    unittest.main()
