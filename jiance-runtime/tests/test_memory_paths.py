"""官方記憶路徑：產品倉加前綴，產品功能 PR 唔當官方記憶。"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    github_memory_source,
    join_memory_path,
)
from parking_review.git_memory import fetch_github_file, github_raw_file_url
from parking_review.official_confirm import list_recently_merged_jiance_prs
from parking_review.reply_refs import is_official_public_url, official_blob_url


def _pr(number: int) -> dict:
    return {
        "number": number,
        "title": f"PR {number}",
        "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
        "body": "",
        "merged": True,
        "merged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "user": {"login": "confirmer"},
        "base": {"ref": "main", "repo": {"full_name": DEFAULT_JIANCE_REPO}},
    }


class MemoryPathTests(unittest.TestCase):
    def test_source_and_blob_use_the_product_folder(self) -> None:
        source = github_memory_source(DEFAULT_JIANCE_REPO, DEFAULT_JIANCE_MEMORY_PREFIX)
        self.assertEqual(source, "github:ChuiKinKeungKenny-2526/FYP-A05/jiance檢測倉")
        self.assertEqual(
            join_memory_path(DEFAULT_JIANCE_MEMORY_PREFIX, "CURRENT_STATUS.md"),
            "jiance檢測倉/CURRENT_STATUS.md",
        )
        url = official_blob_url(
            DEFAULT_JIANCE_REPO,
            "abc12345",
            "PACK.md",
            prefix=DEFAULT_JIANCE_MEMORY_PREFIX,
        )
        self.assertEqual(
            url,
            "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/abc12345/jiance檢測倉/PACK.md",
        )
        self.assertTrue(
            is_official_public_url(
                "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉"
            )
        )
        historical = "https://github.com/ChuiKinKeungKenny-2526/FYP-A05-jiance/blob/abc/PACK.md"
        self.assertFalse(is_official_public_url(historical))
        redirected = official_blob_url(
            "ChuiKinKeungKenny-2526/FYP-A05-jiance",
            "abc12345",
            "PACK.md",
        )
        self.assertNotIn("FYP-A05-jiance", redirected)
        self.assertIn("/jiance檢測倉/PACK.md", redirected)

    def test_only_folder_only_pull_requests_count(self) -> None:
        def fetch(url: str):
            if "/pulls?" in url:
                return [_pr(3), _pr(4), _pr(5)]
            if "/pulls/3/files" in url:
                return [{"filename": "lib/main.dart"}]
            if "/pulls/4/files" in url:
                return [
                    {"filename": "jiance檢測倉/CURRENT_STATUS.md"},
                    {"filename": "README.md"},
                ]
            if "/pulls/5/files" in url:
                return [{"filename": "jiance檢測倉/CURRENT_STATUS.md"}]
            return []

        found = list_recently_merged_jiance_prs(
            DEFAULT_JIANCE_REPO,
            fetch=fetch,
            memory_prefix=DEFAULT_JIANCE_MEMORY_PREFIX,
        )
        self.assertEqual([item.number for item in found], [5])

    def test_raw_file_url_percent_encodes_memory_folder(self) -> None:
        path = join_memory_path(DEFAULT_JIANCE_MEMORY_PREFIX, "PACK.md")
        url = github_raw_file_url(DEFAULT_JIANCE_REPO, "main", path)
        self.assertTrue(url.isascii())
        self.assertEqual(
            url,
            "https://raw.githubusercontent.com/ChuiKinKeungKenny-2526/FYP-A05/main/"
            "jiance%E6%AA%A2%E6%B8%AC%E5%80%89/PACK.md",
        )
        self.assertNotIn("檢測", url)
        self.assertNotIn("測", url)
        self.assertNotIn("倉", url)

    def test_fetch_github_file_requests_the_encoded_url(self) -> None:
        import parking_review.git_memory as git_memory

        seen: list[str] = []

        def fake_get(url: str, accept: str = "text/plain") -> bytes:
            seen.append(url)
            self.assertEqual(accept, "text/plain")
            return "pack".encode("utf-8")

        original = git_memory._http_get
        git_memory._http_get = fake_get
        try:
            text = fetch_github_file(
                DEFAULT_JIANCE_REPO,
                "main",
                join_memory_path(DEFAULT_JIANCE_MEMORY_PREFIX, "PACK.md"),
            )
        finally:
            git_memory._http_get = original
        self.assertEqual(text, "pack")
        self.assertEqual(seen, [
            "https://raw.githubusercontent.com/ChuiKinKeungKenny-2526/FYP-A05/main/"
            "jiance%E6%AA%A2%E6%B8%AC%E5%80%89/PACK.md",
        ])
        self.assertTrue(seen[0].isascii())


if __name__ == "__main__":
    unittest.main()
