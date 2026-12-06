"""Unofficial GitHub↔Discord account mapping collector (Project B only).

Fallback collector for 泊車副駕. When a classmate pastes a complete product
pull request URL or a complete GitHub Actions run URL in the Discord forum
「官方討論」, record their Discord user id against the GitHub account of that
pull request or run only if they look like the same person. Several
consistent pairings are required before a mapping is locked. A helper
pasting someone else's link is not a mapping.

Storage is unofficial and lives only in GCP project fyp-a05-jiance-review,
never in the product cloud total-velocity-507606-q2, and never in official
memory files (PACK.md / HARNESS.md / CURRENT_STATUS.md or other 檢測倉
memory). This module does not post to Discord, does not auto-@ anyone, and
does not open CI explain posts.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Callable, Protocol
from zoneinfo import ZoneInfo

from parking_review.config import PRODUCT_CLOUD_PROJECT, Config
from parking_review.github_events import _author_is_bot, github_api_get_json

log = logging.getLogger(__name__)

PROJECT_B = "fyp-a05-jiance-review"
DEFAULT_OBJECT = "unofficial/github-discord-map/v1.json"
SCHEMA = "github-discord-map-v1"

# Distinct successful pairings (different PR numbers or run ids) to lock.
LOCK_THRESHOLD = 3

# Normalised Discord name vs GitHub login: at or above this, they look like
# the same person.
NAME_SIMILARITY_MIN = 0.72

OFFICIAL_MEMORY_FILES = (
    "PACK.md",
    "HARNESS.md",
    "CURRENT_STATUS.md",
    "MASTER_DESIGN.md",
    "DECISIONS.md",
    "EDGE_CASES.md",
    "DISCORD_USAGE.md",
    "README.md",
    "REPLY_REFS.md",
)

HK = ZoneInfo("Asia/Hong_Kong")

_PRODUCT_REPO = "ChuiKinKeungKenny-2526/FYP-A05"
# Complete https URLs only. A historical issues-repository URL is not a
# product pull request, because the path after FYP-A05 is not /pull.
_PR_URL = re.compile(
    r"https://(?:www\.)?github\.com/ChuiKinKeungKenny-2526/FYP-A05/pull/(\d+)",
    re.IGNORECASE,
)
_RUN_URL = re.compile(
    r"https://(?:www\.)?github\.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/(\d+)",
    re.IGNORECASE,
)
_MENTION = re.compile(r"<@!?(\d+)>")
_CLASS_SUFFIX = re.compile(r"[-_]?2526$")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

# First-person ownership of the pasted PR or run, not generic "我覺得".
_FIRST_PERSON = re.compile(
    r"(?:"
    r"我(?:的|嘅|呢個|呢次)?\s*(?:PR|pr|pull\s*request|檢查|工作流程|run)"
    r"|我(?:開|提交|push|推)(?:咗|了|的|嘅)?"
    r"|my\s+(?:pr|pull\s*request|run|workflow\s*run|actions?\s*run)"
    r"|i\s+(?:opened|submitted|pushed|created)\s+(?:this\s+)?(?:pr|pull\s*request|run)"
    r")",
    re.IGNORECASE,
)

_PROXY = re.compile(
    r"(?:"
    r"幫(?:你|佢|他|她|同學|人)"
    r"|代(?:貼|交|發|開|傳)"
    r"|轉貼"
    r"|(?:佢|他|她|同學|你)(?:嘅|的)\s*(?:PR|pr|pull|檢查|run)"
    r"|呢個係(?:佢|他|她)"
    r"|這是(?:他|她|你|同學)的"
    r"|on\s+behalf"
    r"|for\s+(?:him|her|them|you|someone)"
    r"|(?:your|their|his|her)\s+(?:pr|pull\s*request|run)"
    r"|唔係我(?:的|嘅)?"
    r"|不是我(?:的|開)?"
    r")",
    re.IGNORECASE,
)

JsonFetch = Callable[[str], Any]
TokenGetter = Callable[[], str]


class AccountMapError(RuntimeError):
    """Storage or GitHub lookup failed. Message must never include tokens."""


@dataclass(frozen=True)
class ProductLink:
    kind: str  # pr | actions_run
    source_id: str
    url: str

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.source_id}"


@dataclass(frozen=True)
class MappingSighting:
    """One Discord forum message that may contain a product PR or run URL."""

    discord_user_id: str
    discord_username: str = ""
    discord_display_name: str = ""
    content: str = ""
    message_id: str = ""
    thread_id: str = ""
    thread_name: str = ""
    channel_kind: str = "forum"
    is_bot: bool = False
    is_reaction: bool = False
    extra_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class SamePersonDecision:
    verdict: str  # same_person | proxy | unclear
    reason: str
    similarity: float = 0.0


@dataclass
class CandidateRecord:
    discord_user_id: str
    github_login: str
    source_kind: str
    source_id: str
    source_url: str
    message_id: str = ""
    thread_id: str = ""
    reason: str = ""
    similarity: float = 0.0
    observed_at: str = ""


@dataclass
class LockedMapping:
    discord_user_id: str
    github_login: str
    locked_at: str
    pairing_count: int
    sources: list[str] = field(default_factory=list)


@dataclass
class MappingState:
    schema: str = SCHEMA
    official: bool = False
    project: str = PROJECT_B
    candidates: list[CandidateRecord] = field(default_factory=list)
    locked: list[LockedMapping] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    generation: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "official": False,
            "project": PROJECT_B,
            "candidates": [
                {
                    "discord_user_id": c.discord_user_id,
                    "github_login": c.github_login,
                    "source_kind": c.source_kind,
                    "source_id": c.source_id,
                    "source_url": c.source_url,
                    "message_id": c.message_id,
                    "thread_id": c.thread_id,
                    "reason": c.reason,
                    "similarity": c.similarity,
                    "observed_at": c.observed_at,
                }
                for c in self.candidates
            ],
            "locked": [
                {
                    "discord_user_id": m.discord_user_id,
                    "github_login": m.github_login,
                    "locked_at": m.locked_at,
                    "pairing_count": m.pairing_count,
                    "sources": list(m.sources),
                }
                for m in self.locked
            ],
            "rejected": list(self.rejected),
        }


class MappingStore(Protocol):
    def load(self) -> MappingState: ...

    def save(self, state: MappingState) -> MappingState: ...


def now_hk() -> str:
    return datetime.now(HK).strftime("%Y-%m-%dT%H:%M:%S%z")


def normalize_identity(raw: str) -> str:
    text = (raw or "").strip().lower()
    text = re.sub(r"#\d+$", "", text)
    text = _CLASS_SUFFIX.sub("", text)
    return _NON_ALNUM.sub("", text)


def name_similarity(github_login: str, *discord_names: str) -> float:
    target = normalize_identity(github_login)
    if not target:
        return 0.0
    best = 0.0
    for name in discord_names:
        other = normalize_identity(name)
        if not other:
            continue
        if other == target:
            return 1.0
        shorter, longer = (other, target) if len(other) <= len(target) else (target, other)
        if len(shorter) >= 4 and shorter in longer:
            best = max(best, 0.9)
            continue
        ratio = SequenceMatcher(None, other, target).ratio()
        best = max(best, ratio)
    return best


def extract_product_links(*texts: str) -> list[ProductLink]:
    """Return complete product PR or Actions run URLs. Incomplete refs are ignored."""
    blob = "\n".join(t or "" for t in texts)
    found: dict[str, ProductLink] = {}
    for match in _PR_URL.finditer(blob):
        number = match.group(1)
        url = f"https://github.com/{_PRODUCT_REPO}/pull/{number}"
        link = ProductLink("pr", number, url)
        found[link.key] = link
    for match in _RUN_URL.finditer(blob):
        run_id = match.group(1)
        url = f"https://github.com/{_PRODUCT_REPO}/actions/runs/{run_id}"
        link = ProductLink("actions_run", run_id, url)
        found[link.key] = link
    return list(found.values())


def classify_same_person(
    sighting: MappingSighting,
    github_login: str,
) -> SamePersonDecision:
    """Decide same-person vs proxy-paste vs unclear. Does not lock."""
    if sighting.is_bot or not (sighting.discord_user_id or "").strip():
        return SamePersonDecision("unclear", "missing_or_bot_discord_user", 0.0)
    login = (github_login or "").strip()
    if not login or _author_is_bot(login, ""):
        return SamePersonDecision("unclear", "missing_or_bot_github_login", 0.0)

    content = sighting.content or ""
    mentions = [mid for mid in _MENTION.findall(content) if mid != sighting.discord_user_id]
    if mentions:
        return SamePersonDecision("proxy", "mentions_another_user", 0.0)
    if _PROXY.search(content):
        return SamePersonDecision("proxy", "helper_language", 0.0)

    similarity = name_similarity(
        login,
        sighting.discord_username,
        sighting.discord_display_name,
    )
    first_person = bool(_FIRST_PERSON.search(content))
    if similarity >= NAME_SIMILARITY_MIN:
        return SamePersonDecision("same_person", "name_similarity", similarity)
    if first_person:
        # Nicknames often do not resemble the GitHub login; first-person
        # ownership of the link still counts as a candidate, not a lock.
        return SamePersonDecision("same_person", "first_person", similarity)
    return SamePersonDecision("unclear", "no_resemblance", similarity)


def _norm_login(login: str) -> str:
    return (login or "").strip().lstrip("@").lower()


def locked_discord_id_for_github(state: MappingState, github_login: str) -> str:
    want = _norm_login(github_login)
    for item in state.locked:
        if _norm_login(item.github_login) == want:
            return item.discord_user_id
    return ""


def locked_github_for_discord(state: MappingState, discord_user_id: str) -> str:
    want = str(discord_user_id or "")
    for item in state.locked:
        if item.discord_user_id == want:
            return item.github_login
    return ""


def _has_conflict(state: MappingState, discord_user_id: str, github_login: str) -> str:
    want_login = _norm_login(github_login)
    locked_gh = locked_github_for_discord(state, discord_user_id)
    if locked_gh and _norm_login(locked_gh) != want_login:
        return "discord_locked_to_other_github"
    locked_dc = locked_discord_id_for_github(state, github_login)
    if locked_dc and locked_dc != discord_user_id:
        return "github_locked_to_other_discord"
    for item in state.candidates:
        if item.discord_user_id == discord_user_id and _norm_login(item.github_login) != want_login:
            return "discord_has_other_github_candidates"
        if _norm_login(item.github_login) == want_login and item.discord_user_id != discord_user_id:
            return "github_has_other_discord_candidates"
    return ""


def _distinct_sources(state: MappingState, discord_user_id: str, github_login: str) -> list[str]:
    want = _norm_login(github_login)
    keys: list[str] = []
    seen: set[str] = set()
    for item in state.candidates:
        if item.discord_user_id != discord_user_id:
            continue
        if _norm_login(item.github_login) != want:
            continue
        key = f"{item.source_kind}:{item.source_id}"
        if key in seen:
            continue
        seen.add(key)
        keys.append(key)
    return keys


def apply_observation(
    state: MappingState,
    *,
    sighting: MappingSighting,
    link: ProductLink,
    github_login: str,
    decision: SamePersonDecision,
    observed_at: str = "",
) -> str:
    """Mutate state for one classified link. Returns the action taken."""
    when = observed_at or now_hk()
    login = (github_login or "").strip()
    if decision.verdict == "proxy":
        state.rejected.append(
            {
                "discord_user_id": sighting.discord_user_id,
                "github_login": login,
                "source_kind": link.kind,
                "source_id": link.source_id,
                "source_url": link.url,
                "message_id": sighting.message_id,
                "reason": decision.reason,
                "observed_at": when,
            }
        )
        if len(state.rejected) > 200:
            state.rejected = state.rejected[-200:]
        return "rejected_proxy"
    if decision.verdict != "same_person":
        return "skipped_unclear"
    conflict = _has_conflict(state, sighting.discord_user_id, login)
    if conflict:
        state.rejected.append(
            {
                "discord_user_id": sighting.discord_user_id,
                "github_login": login,
                "source_kind": link.kind,
                "source_id": link.source_id,
                "source_url": link.url,
                "message_id": sighting.message_id,
                "reason": conflict,
                "observed_at": when,
            }
        )
        if len(state.rejected) > 200:
            state.rejected = state.rejected[-200:]
        return f"rejected_{conflict}"

    already_locked = locked_github_for_discord(state, sighting.discord_user_id)
    if already_locked and _norm_login(already_locked) == _norm_login(login):
        # Already locked; still record a new distinct source for the audit trail.
        pass

    for item in state.candidates:
        if (
            item.discord_user_id == sighting.discord_user_id
            and _norm_login(item.github_login) == _norm_login(login)
            and item.source_kind == link.kind
            and item.source_id == link.source_id
        ):
            return "duplicate_source"

    state.candidates.append(
        CandidateRecord(
            discord_user_id=sighting.discord_user_id,
            github_login=login,
            source_kind=link.kind,
            source_id=link.source_id,
            source_url=link.url,
            message_id=sighting.message_id,
            thread_id=sighting.thread_id,
            reason=decision.reason,
            similarity=decision.similarity,
            observed_at=when,
        )
    )
    if already_locked and _norm_login(already_locked) == _norm_login(login):
        return "recorded_already_locked"

    sources = _distinct_sources(state, sighting.discord_user_id, login)
    if len(sources) >= LOCK_THRESHOLD:
        state.locked.append(
            LockedMapping(
                discord_user_id=sighting.discord_user_id,
                github_login=login,
                locked_at=when,
                pairing_count=len(sources),
                sources=sources,
            )
        )
        return "locked"
    return "recorded_candidate"


def github_login_for_link(link: ProductLink, *, fetch: JsonFetch | None = None) -> str:
    """Read-only lookup of the human GitHub account for a product PR or run."""
    getter = fetch or github_api_get_json
    repo = _PRODUCT_REPO
    if link.kind == "pr":
        data = getter(f"https://api.github.com/repos/{repo}/pulls/{link.source_id}")
        user = data.get("user") if isinstance(data, dict) else None
        if not isinstance(user, dict):
            return ""
        login = str(user.get("login") or "").strip()
        typ = str(user.get("type") or "").strip()
        if not login or _author_is_bot(login, typ):
            return ""
        return login
    if link.kind == "actions_run":
        data = getter(f"https://api.github.com/repos/{repo}/actions/runs/{link.source_id}")
        if not isinstance(data, dict):
            return ""
        actor = data.get("actor") if isinstance(data.get("actor"), dict) else {}
        login = str(actor.get("login") or "").strip()
        typ = str(actor.get("type") or "").strip()
        if login and not _author_is_bot(login, typ):
            # Prefer the original actor, not triggering_actor (a re-runner
            # may be a helper).
            return login
        prs = data.get("pull_requests") if isinstance(data.get("pull_requests"), list) else []
        for pr in prs:
            if not isinstance(pr, dict):
                continue
            number = pr.get("number")
            if not number:
                continue
            pr_data = getter(f"https://api.github.com/repos/{repo}/pulls/{int(number)}")
            user = pr_data.get("user") if isinstance(pr_data, dict) else None
            if not isinstance(user, dict):
                continue
            login = str(user.get("login") or "").strip()
            typ = str(user.get("type") or "").strip()
            if login and not _author_is_bot(login, typ):
                return login
        return ""
    return ""


def resolve_map_project(config: Config | None) -> str:
    raw = ""
    if config is not None:
        raw = (config.account_map_project or "").strip()
    if not raw:
        raw = PROJECT_B
    if raw == PRODUCT_CLOUD_PROJECT:
        raise AccountMapError("refusing to store mappings in the product cloud")
    if raw != PROJECT_B:
        raise AccountMapError("mappings may only be stored in Project B")
    return raw


def map_store_configured(config: Config | None) -> bool:
    if config is None:
        return False
    bucket = (config.account_map_bucket or "").strip()
    if not bucket:
        return False
    try:
        resolve_map_project(config)
    except AccountMapError:
        return False
    if PRODUCT_CLOUD_PROJECT in bucket:
        return False
    return True


def collect_account_map(
    sighting: MappingSighting,
    config: Config | None = None,
    *,
    store: MappingStore | None = None,
    fetch: JsonFetch | None = None,
) -> list[str]:
    """Process one forum sighting. Returns action labels. Never posts to Discord."""
    if sighting.is_bot or sighting.is_reaction:
        return ["skipped_not_collectable"]
    if sighting.channel_kind != "forum":
        return ["skipped_not_forum"]
    if not (sighting.discord_user_id or "").strip():
        return ["skipped_not_collectable"]
    texts = [sighting.content, *sighting.extra_urls]
    links = extract_product_links(*texts)
    if not links:
        return ["skipped_no_complete_url"]
    if store is None:
        if not map_store_configured(config):
            log.info(
                "unofficial GitHub-Discord map skipped: GITHUB_DISCORD_MAP_BUCKET is not set"
            )
            return ["skipped_store_unconfigured"]
        store = GcsMappingStore.from_config(config)

    logins: list[tuple[ProductLink, str]] = []
    unique_logins: set[str] = set()
    for link in links:
        try:
            login = github_login_for_link(link, fetch=fetch)
        except Exception as exc:
            log.warning(
                "account map: GitHub lookup failed for %s (%s)",
                link.key,
                _brief(exc),
            )
            continue
        if not login:
            continue
        logins.append((link, login))
        unique_logins.add(_norm_login(login))
    if not logins:
        return ["skipped_no_github_login"]
    if len(unique_logins) > 1:
        # One message pointing at two different authors is not a self-mapping.
        return ["skipped_mixed_authors"]

    state = store.load()
    actions: list[str] = []
    for link, login in logins:
        decision = classify_same_person(sighting, login)
        actions.append(
            apply_observation(
                state,
                sighting=sighting,
                link=link,
                github_login=login,
                decision=decision,
            )
        )
    store.save(state)
    return actions


def sighting_from_message(message: Any, *, channel_kind: str) -> MappingSighting:
    author = getattr(message, "author", None)
    extra: list[str] = []
    for embed in list(getattr(message, "embeds", None) or []):
        url = str(getattr(embed, "url", "") or "")
        if url:
            extra.append(url)
        # discord.Embed may expose a dict-like or attribute interface.
        if isinstance(embed, dict):
            if embed.get("url"):
                extra.append(str(embed.get("url")))
    return MappingSighting(
        discord_user_id=str(getattr(author, "id", "") or ""),
        discord_username=str(getattr(author, "name", "") or ""),
        discord_display_name=str(
            getattr(author, "display_name", None)
            or getattr(author, "global_name", None)
            or getattr(author, "name", "")
            or ""
        ),
        content=str(getattr(message, "content", "") or ""),
        message_id=str(getattr(message, "id", "") or ""),
        thread_id=str(getattr(getattr(message, "channel", None), "id", "") or ""),
        thread_name=str(getattr(getattr(message, "channel", None), "name", "") or ""),
        channel_kind=channel_kind,
        is_bot=bool(getattr(author, "bot", False)),
        is_reaction=False,
        extra_urls=tuple(extra),
    )


def _brief(exc: BaseException) -> str:
    raw = str(exc or "").replace("\n", " ").strip()[:200]
    lowered = raw.lower()
    if "token" in lowered or "authorization" in lowered or "bearer " in lowered:
        return type(exc).__name__
    return raw or type(exc).__name__


class MemoryMappingStore:
    """In-process store for tests. Not used in production."""

    def __init__(self, state: MappingState | None = None):
        self.state = state or MappingState()

    def load(self) -> MappingState:
        return self.state

    def save(self, state: MappingState) -> MappingState:
        self.state = state
        return state


def _assert_project_b_bucket(project: str, bucket: str) -> None:
    project = (project or "").strip()
    bucket = (bucket or "").strip()
    if not bucket:
        raise AccountMapError("GITHUB_DISCORD_MAP_BUCKET is missing")
    if project == PRODUCT_CLOUD_PROJECT or PRODUCT_CLOUD_PROJECT in bucket:
        raise AccountMapError("refusing to store mappings in the product cloud")
    if project != PROJECT_B:
        raise AccountMapError("mappings may only be stored in Project B")
    if bucket.startswith("gs://"):
        bucket = bucket[len("gs://") :].split("/", 1)[0]
    if not bucket or "/" in bucket:
        raise AccountMapError("invalid GITHUB_DISCORD_MAP_BUCKET")
    for name in OFFICIAL_MEMORY_FILES:
        if name.lower() in bucket.lower():
            raise AccountMapError("refusing a bucket name that resembles official memory")


def metadata_access_token() -> str:
    """ADC via the Cloud Run metadata server. Never log the return value.

    Do not create or read a downloadable service-account JSON key.
    """
    url = (
        "http://metadata.google.internal/computeMetadata/v1/"
        "instance/service-accounts/default/token"
    )
    req = urllib.request.Request(
        url,
        headers={"Metadata-Flavor": "Google"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
    except Exception as exc:
        raise AccountMapError(f"metadata token failed: {_brief(exc)}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise AccountMapError("metadata token was not JSON") from exc
    token = str((data or {}).get("access_token") or "").strip()
    if not token:
        raise AccountMapError("metadata token missing access_token")
    return token


class GcsMappingStore:
    """Unofficial JSON object in a Project B bucket. No service-account key file."""

    def __init__(
        self,
        *,
        project: str,
        bucket: str,
        object_name: str = DEFAULT_OBJECT,
        token_getter: TokenGetter | None = None,
        urlopen: Callable[..., Any] | None = None,
    ):
        if bucket.startswith("gs://"):
            bucket = bucket[len("gs://") :].split("/", 1)[0]
        _assert_project_b_bucket(project, bucket)
        object_name = (object_name or DEFAULT_OBJECT).strip().lstrip("/") or DEFAULT_OBJECT
        for name in OFFICIAL_MEMORY_FILES:
            if object_name.rstrip("/").endswith(name) or name in object_name.split("/"):
                raise AccountMapError("refusing to write official memory filenames")
        self.project = project
        self.bucket = bucket
        self.object_name = object_name
        self._token_getter = token_getter or metadata_access_token
        self._urlopen = urlopen or urllib.request.urlopen

    @classmethod
    def from_config(cls, config: Config | None) -> "GcsMappingStore":
        cfg = config or Config()
        project = resolve_map_project(cfg)
        bucket = (cfg.account_map_bucket or "").strip()
        object_name = (cfg.account_map_object or DEFAULT_OBJECT).strip() or DEFAULT_OBJECT
        return cls(project=project, bucket=bucket, object_name=object_name)

    def _headers(self) -> dict[str, str]:
        token = (self._token_getter() or "").strip()
        if not token:
            raise AccountMapError("missing access token for unofficial map store")
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

    def _object_url(self, *, alt_media: bool = False, upload: bool = False, generation: int | None = None) -> str:
        quoted = urllib.parse.quote(self.object_name, safe="")
        if upload:
            qs = {
                "uploadType": "media",
                "name": self.object_name,
                "ifGenerationMatch": "0" if generation in (None, 0) else str(generation),
            }
            return "https://storage.googleapis.com/upload/storage/v1/b/" + self.bucket + "/o?" + urllib.parse.urlencode(qs)
        url = f"https://storage.googleapis.com/storage/v1/b/{self.bucket}/o/{quoted}"
        if alt_media:
            url += "?alt=media"
        return url

    def load(self) -> MappingState:
        headers = self._headers()
        meta_req = urllib.request.Request(self._object_url(), headers=headers, method="GET")
        try:
            with self._urlopen(meta_req, timeout=20) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return MappingState(generation=0)
            raise AccountMapError(f"GCS metadata HTTP {exc.code}") from exc
        except Exception as exc:
            raise AccountMapError(f"GCS metadata failed: {_brief(exc)}") from exc
        generation = int(meta.get("generation") or 0)
        media_req = urllib.request.Request(
            self._object_url(alt_media=True), headers=headers, method="GET"
        )
        try:
            with self._urlopen(media_req, timeout=20) as resp:
                raw = resp.read()
        except Exception as exc:
            raise AccountMapError(f"GCS media failed: {_brief(exc)}") from exc
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError as exc:
            raise AccountMapError("unofficial map object was not JSON") from exc
        return _state_from_json(data, generation=generation)

    def save(self, state: MappingState) -> MappingState:
        payload = json.dumps(state.to_json(), ensure_ascii=False, indent=2).encode("utf-8")
        headers = self._headers()
        headers["Content-Type"] = "application/json; charset=utf-8"
        gen = 0 if state.generation is None else int(state.generation)
        req = urllib.request.Request(
            self._object_url(upload=True, generation=gen),
            data=payload,
            headers=headers,
            method="POST",
        )
        try:
            with self._urlopen(req, timeout=20) as resp:
                meta = json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            raise AccountMapError(f"GCS upload HTTP {exc.code}") from exc
        except Exception as exc:
            raise AccountMapError(f"GCS upload failed: {_brief(exc)}") from exc
        state.generation = int(meta.get("generation") or gen)
        return state


def _state_from_json(data: dict[str, Any], *, generation: int | None) -> MappingState:
    raw = data or {}
    candidates: list[CandidateRecord] = []
    for item in raw.get("candidates") or []:
        if not isinstance(item, dict):
            continue
        candidates.append(
            CandidateRecord(
                discord_user_id=str(item.get("discord_user_id") or ""),
                github_login=str(item.get("github_login") or ""),
                source_kind=str(item.get("source_kind") or ""),
                source_id=str(item.get("source_id") or ""),
                source_url=str(item.get("source_url") or ""),
                message_id=str(item.get("message_id") or ""),
                thread_id=str(item.get("thread_id") or ""),
                reason=str(item.get("reason") or ""),
                similarity=float(item.get("similarity") or 0.0),
                observed_at=str(item.get("observed_at") or ""),
            )
        )
    locked: list[LockedMapping] = []
    for item in raw.get("locked") or []:
        if not isinstance(item, dict):
            continue
        locked.append(
            LockedMapping(
                discord_user_id=str(item.get("discord_user_id") or ""),
                github_login=str(item.get("github_login") or ""),
                locked_at=str(item.get("locked_at") or ""),
                pairing_count=int(item.get("pairing_count") or 0),
                sources=[str(s) for s in (item.get("sources") or [])],
            )
        )
    rejected = [item for item in (raw.get("rejected") or []) if isinstance(item, dict)]
    return MappingState(
        schema=SCHEMA,
        official=False,
        project=PROJECT_B,
        candidates=candidates,
        locked=locked,
        rejected=rejected,
        generation=generation,
    )


