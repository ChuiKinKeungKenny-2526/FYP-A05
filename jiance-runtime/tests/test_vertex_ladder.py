"""Offline tests for the first-line 429 ladder and the existing busy-notice retry.

No live Vertex, Discord, or GCP calls.
"""

from __future__ import annotations

import asyncio
import inspect
import unittest

from parking_review.classmate_ux import (
    DEFERRED_SUPPLEMENT_NOTICE,
    SUPPLEMENT_DISCLAIMER_EVERYDAY,
    SUPPLEMENT_FOLLOWUP_NOTICE,
)
from parking_review.config import DEFAULT_VERTEX_FAILOVER_PROJECTS, PRODUCT_CLOUD_PROJECT, Config
from parking_review.llm import (
    SHOWN_CALLABLE_BACKUP_PROJECTS,
    VERTEX_EU_HOST,
    VertexLlm,
    _RungUnavailable,
    endpoint_allowed,
    get_llm,
    is_resource_exhausted,
    pin_vertex_eu_client,
    vertex_generate_url,
)
from parking_review.models import Citation, ForumEvent, OfficialMemory, Reply, ThreadMessage
from parking_review.supplement_retry import (
    DeferredSupplementJob,
    find_unresolved_deferred_job,
    followup_after_first_line,
    retry_deferred_supplement,
)
from parking_review.usages import Usage

PRIMARY = "fyp-a05-jiance-review"
STANDBY = "fyp-a05-jiance-standby"
STANDBY_3 = "fyp-a05-jiance-standby-3"
FAST = "gemini-4-hydrogen"
DEEP = "gemini-4-neon"


class Quota(Exception):
    """HTTP is not 429. The Vertex JSON status is still RESOURCE_EXHAUSTED."""

    def __init__(self) -> None:
        super().__init__("upstream")
        self.status_code = 500
        self.body = b'{"error":{"code":500,"status":"RESOURCE_EXHAUSTED","message":"busy"}}'


class Denied(Exception):
    def __init__(self) -> None:
        super().__init__("nope")
        self.status_code = 403
        self.body = b'{"error":{"status":"PERMISSION_DENIED","message":"nope"}}'


def _client(**kwargs: object) -> VertexLlm:
    params: dict[str, object] = {
        "project": PRIMARY,
        "location": "global",
        "model_fast": FAST,
        "model_deep": DEEP,
        "failover_projects": DEFAULT_VERTEX_FAILOVER_PROJECTS,
    }
    params.update(kwargs)
    return VertexLlm(**params)  # type: ignore[arg-type]


def _record(client: VertexLlm, script):
    """Replace _call. script(model, project, location) returns text or raises."""
    seen: list[tuple[str, str, str]] = []
    state = {"open": 0, "max": 0}

    def fake(model, system, user, thinking):
        state["open"] += 1
        state["max"] = max(state["max"], state["open"])
        project = client._active_project
        location = client._active_location
        seen.append((model, project, location))
        try:
            return script(model, project, location)
        finally:
            state["open"] -= 1

    client._call = fake  # type: ignore[method-assign]
    return seen, state


class ExhaustedDetectionTests(unittest.TestCase):
    def test_json_status_counts_when_http_is_not_429(self) -> None:
        self.assertTrue(is_resource_exhausted(Quota()))
        status_only = Exception("upstream")
        status_only.status = "RESOURCE_EXHAUSTED"  # type: ignore[attr-defined]
        self.assertTrue(is_resource_exhausted(status_only))
        self.assertTrue(is_resource_exhausted(type("E", (Exception,), {"status_code": 429})("x")))

    def test_permission_denied_is_not_quota(self) -> None:
        self.assertFalse(is_resource_exhausted(Denied()))
        self.assertFalse(is_resource_exhausted(RuntimeError("temporary")))


class LadderTests(unittest.TestCase):
    def test_models_stay_on_the_current_defaults(self) -> None:
        client = VertexLlm(PRIMARY, "global", "", "")
        self.assertEqual(client.model_fast, FAST)
        self.assertEqual(client.model_deep, DEEP)
        source = inspect.getsource(VertexLlm._generate_sdk)
        self.assertNotIn("maxOutputTokens", source)
        self.assertNotIn("max_output", source.lower())

    def test_default_walk_is_primary_standby_then_primary_eu(self) -> None:
        self.assertEqual(SHOWN_CALLABLE_BACKUP_PROJECTS, (STANDBY, STANDBY_3))
        client = _client()
        self.assertEqual(
            client.quota_rungs(),
            ((PRIMARY, "global"), (STANDBY, "global"), (PRIMARY, "eu")),
        )
        self.assertNotIn(STANDBY_3, [name for name, _loc in client.quota_rungs()])

    def test_success_does_not_load_balance(self) -> None:
        client = _client()
        seen, state = _record(client, lambda model, project, location: "ok")
        self.assertEqual(client.generate(system="s", user="u"), "ok")
        self.assertEqual(seen, [(FAST, PRIMARY, "global")])
        self.assertEqual(state["max"], 1)

    def test_quota_walks_global_then_eu_and_not_us(self) -> None:
        client = _client()

        def script(model, project, location):
            if location != "eu":
                raise Quota()
            return "eu-ok"

        seen, state = _record(client, script)
        self.assertEqual(client.generate(system="s", user="u"), "eu-ok")
        self.assertEqual(
            seen,
            [
                (FAST, PRIMARY, "global"),
                (FAST, STANDBY, "global"),
                (FAST, PRIMARY, "eu"),
            ],
        )
        self.assertEqual(state["max"], 1)
        self.assertNotIn("us", [loc for _m, _p, loc in seen])
        self.assertNotIn(STANDBY_3, [project for _m, project, _loc in seen])

    def test_non_quota_does_not_walk(self) -> None:
        client = _client()
        def deny(model, project, location):
            raise Denied()

        seen, _state = _record(client, deny)
        with self.assertRaises(Denied):
            client.generate(system="s", user="u")
        self.assertEqual([item[2] for item in seen], ["global"])

    def test_deep_failure_tries_fast_on_the_same_rung_before_eu(self) -> None:
        client = _client()

        def script(model, project, location):
            if location == "global" and model == DEEP:
                raise RuntimeError("deep down")
            if location == "global" and model == FAST:
                raise Quota()
            if location == "eu" and model == DEEP:
                raise RuntimeError("eu deep down")
            return "fast-eu"

        seen, state = _record(client, script)
        self.assertEqual(client.generate(system="s", user="u", deep=True), "fast-eu")
        self.assertEqual(
            seen,
            [
                (DEEP, PRIMARY, "global"),
                (FAST, PRIMARY, "global"),
                (DEEP, STANDBY, "global"),
                (FAST, STANDBY, "global"),
                (DEEP, PRIMARY, "eu"),
                (FAST, PRIMARY, "eu"),
            ],
        )
        self.assertEqual(state["max"], 1)

    def test_shown_backup_is_one_global_project_then_eu_not_a_third(self) -> None:
        client = _client(
            callable_backup_projects=(STANDBY, STANDBY_3, "us-central1"),
        )
        self.assertEqual(
            client.quota_rungs(),
            ((PRIMARY, "global"), (STANDBY, "global"), (PRIMARY, "eu")),
        )

        def script(model, project, location):
            if location == "eu":
                return "eu-ok"
            raise Quota()

        seen, _state = _record(client, script)
        self.assertEqual(client.generate(system="s", user="u"), "eu-ok")
        self.assertEqual(
            [(project, location) for _model, project, location in seen],
            [(PRIMARY, "global"), (STANDBY, "global"), (PRIMARY, "eu")],
        )

    def test_backup_permission_error_stops_before_eu(self) -> None:
        client = _client(callable_backup_projects=(STANDBY, STANDBY_3))

        def script(model, project, location):
            if project == STANDBY:
                raise Denied()
            raise Quota()

        seen, _state = _record(client, script)
        with self.assertRaises(Denied):
            client.generate(system="s", user="u")
        self.assertEqual(
            [(project, location) for _model, project, location in seen],
            [(PRIMARY, "global"), (STANDBY, "global")],
        )

    def test_unpinned_eu_keeps_the_quota_error(self) -> None:
        client = _client()

        def script(model, project, location):
            if location == "eu":
                raise _RungUnavailable("eu host was not pinned")
            raise Quota()

        _record(client, script)
        with self.assertRaises(Quota):
            client.generate(system="s", user="u")

    def test_us_location_is_refused_before_a_call(self) -> None:
        client = _client(location="us-central1")
        called = {"n": 0}

        def fake(*_args, **_kwargs):
            called["n"] += 1
            return "no"

        client._call = fake  # type: ignore[method-assign]
        with self.assertRaises(RuntimeError):
            client.generate(system="s", user="u")
        self.assertEqual(called["n"], 0)

    def test_product_cloud_is_refused(self) -> None:
        with self.assertRaises(RuntimeError):
            VertexLlm(PRODUCT_CLOUD_PROJECT, "global", FAST, DEEP)

    def test_get_llm_walks_first_standby_then_primary_eu(self) -> None:
        client = get_llm(
            "vertex",
            vertex_project=PRIMARY,
            vertex_location="global",
            vertex_model_fast=FAST,
            vertex_model_deep=DEEP,
            vertex_failover_projects=f"{STANDBY},{STANDBY_3}",
        )
        self.assertIsInstance(client, VertexLlm)
        assert isinstance(client, VertexLlm)
        self.assertEqual(client.callable_backup_projects, (STANDBY, STANDBY_3))
        self.assertEqual(
            client.quota_rungs(),
            ((PRIMARY, "global"), (STANDBY, "global"), (PRIMARY, "eu")),
        )


class EuHostTests(unittest.TestCase):
    def test_eu_url_uses_the_rep_host(self) -> None:
        url = vertex_generate_url(PRIMARY, "eu", FAST)
        self.assertEqual(
            url,
            "https://aiplatform.eu.rep.googleapis.com/v1/projects/"
            + PRIMARY
            + "/locations/eu/publishers/google/models/"
            + FAST
            + ":generateContent",
        )
        self.assertTrue(endpoint_allowed(url))
        self.assertIn(VERTEX_EU_HOST, url)
        call_source = inspect.getsource(VertexLlm._call)
        self.assertIn("genai.Client(vertexai=True, project=target, location=loc)", call_source)
        global_url = vertex_generate_url(PRIMARY, "global", FAST)
        self.assertTrue(global_url.startswith("https://aiplatform.googleapis.com/v1/"))
        self.assertTrue(endpoint_allowed(global_url))

    def test_legacy_eu_and_us_hosts_are_rejected(self) -> None:
        legacy = (
            "https://eu-aiplatform.googleapis.com/v1/projects/"
            + PRIMARY
            + "/locations/eu/publishers/google/models/"
            + FAST
            + ":generateContent"
        )
        us = (
            "https://aiplatform.us.rep.googleapis.com/v1/projects/"
            + PRIMARY
            + "/locations/us/publishers/google/models/"
            + FAST
            + ":generateContent"
        )
        self.assertFalse(endpoint_allowed(legacy))
        self.assertFalse(endpoint_allowed(us))
        self.assertFalse(endpoint_allowed(legacy.replace("https://", "http://")))
        with self.assertRaises(RuntimeError):
            vertex_generate_url(PRIMARY, "us", FAST)
        with self.assertRaises(RuntimeError):
            vertex_generate_url(PRODUCT_CLOUD_PROJECT, "eu", FAST)

    def test_pin_replaces_the_legacy_host_before_generate(self) -> None:
        client = _client()
        sent: list[tuple[str, str]] = []

        class Options:
            def __init__(self) -> None:
                self.base_url = "https://eu-aiplatform.googleapis.com/"
                self.api_version = "v1beta1"

        class Api:
            def __init__(self) -> None:
                self._http_options = Options()

        class FakeClient:
            def __init__(self) -> None:
                self._api_client = Api()

        fake = FakeClient()

        def generate(sdk_client, model, system, user, thinking):
            options = sdk_client._api_client._http_options
            sent.append((options.base_url, options.api_version))
            return "pinned"

        client._generate_sdk = generate  # type: ignore[method-assign]
        text = client._call_eu(FAST, "s", "u", "high", PRIMARY, client_factory=lambda _project: fake)
        self.assertEqual(text, "pinned")
        self.assertEqual(sent, [("https://aiplatform.eu.rep.googleapis.com/", "v1")])
        self.assertTrue(pin_vertex_eu_client(fake))

    def test_unpinnable_client_does_not_generate(self) -> None:
        client = _client()

        def generate(*_args, **_kwargs):
            raise AssertionError("sent")

        client._generate_sdk = generate  # type: ignore[method-assign]
        with self.assertRaises(_RungUnavailable):
            client._call_eu(FAST, "s", "u", "high", PRIMARY, client_factory=lambda _project: object())


class NoticeRetryTests(unittest.TestCase):
    def test_followup_reuses_the_existing_busy_sentence(self) -> None:
        cite = Citation(pack_version="PACK", commit_sha="abc")
        first = Reply(text="程式第一行。", citation=cite)
        enriched = Reply(
            text=first.text + "\n\n" + DEFERRED_SUPPLEMENT_NOTICE,
            citation=cite,
        )
        self.assertEqual(followup_after_first_line(first, enriched), DEFERRED_SUPPLEMENT_NOTICE)
        self.assertIn("模型暫時忙，補充稍後會再出", DEFERRED_SUPPLEMENT_NOTICE)

    def test_retry_posts_the_existing_followup_or_stays_quiet(self) -> None:
        cite = Citation(pack_version="PACK", commit_sha="abc")
        job = DeferredSupplementJob(thread_id="42", key="42:b1", user_content="問題")
        memory = OfficialMemory(commit_sha="abc", pack_version="PACK", files={})

        def ready(event, config=None, memory=None):
            self.assertEqual(event.thread_id, "42")
            return Reply(
                text=SUPPLEMENT_DISCLAIMER_EVERYDAY + "\n補完",
                citation=cite,
            )

        text = retry_deferred_supplement(job, Config(), memory, handle_event=ready)
        self.assertTrue(text.startswith(SUPPLEMENT_FOLLOWUP_NOTICE))
        self.assertIn("補完", text)
        self.assertNotIn("模型暫時忙", text)

        def still_busy(event, config=None, memory=None):
            return Reply(text="程式第一行。\n" + DEFERRED_SUPPLEMENT_NOTICE, citation=cite)

        self.assertEqual(
            retry_deferred_supplement(job, Config(), memory, handle_event=still_busy),
            "",
        )

    def test_unresolved_notice_stays_on_the_original_thread(self) -> None:
        messages = [
            ThreadMessage(author="同學", content="問題", is_bot=False, message_id="u1"),
            ThreadMessage(
                author="機械人",
                content=DEFERRED_SUPPLEMENT_NOTICE,
                is_bot=True,
                message_id="b1",
            ),
        ]
        job = find_unresolved_deferred_job(messages, thread_id="42")
        self.assertIsNotNone(job)
        assert job is not None
        self.assertEqual(job.thread_id, "42")
        self.assertEqual(job.deferred_message_id, "b1")
        self.assertEqual(job.user_content, "問題")
        messages.append(
            ThreadMessage(
                author="機械人",
                content=SUPPLEMENT_FOLLOWUP_NOTICE + "\n\n" + SUPPLEMENT_DISCLAIMER_EVERYDAY + "\nok",
                is_bot=True,
                message_id="b2",
            )
        )
        self.assertIsNone(find_unresolved_deferred_job(messages, thread_id="42"))

    def test_first_line_is_sent_before_the_model_wait(self) -> None:
        import parking_review.discord_adapter as adapter

        cite = Citation(pack_version="PACK", commit_sha="abc")
        first = Reply(text="程式第一行。", citation=cite)
        enriched = Reply(text=first.text + "\n\n" + DEFERRED_SUPPLEMENT_NOTICE, citation=cite)
        order: list[object] = []

        def programmatic(event, config=None, memory=None):
            order.append("program")
            return first

        def enrich(reply, event, memory=None, config=None):
            order.append("model")
            self.assertIn(("send", first.text), order)
            return enriched

        scheduled: dict[str, object] = {}

        def schedule(bot, config, channel, event, delay=None):
            scheduled["channel"] = channel
            scheduled["thread_id"] = event.thread_id

        class Channel:
            async def send(self, content, **kwargs):
                order.append(("send", content))

        channel = Channel()
        saved = (
            adapter.handle_event_programmatic,
            adapter.enrich_programmatic_reply,
            adapter.needs_vertex_enrich,
            adapter.schedule_deferred_retry,
            adapter.schedule_qa_archive,
            adapter._schedule_status_if_recorded,
        )
        adapter.handle_event_programmatic = programmatic
        adapter.enrich_programmatic_reply = enrich
        adapter.needs_vertex_enrich = lambda *args, **kwargs: True
        adapter.schedule_deferred_retry = schedule
        adapter.schedule_qa_archive = lambda *args, **kwargs: None
        adapter._schedule_status_if_recorded = lambda *args, **kwargs: None
        event = ForumEvent(
            usage=Usage.QUERY,
            content="現況點呀",
            thread_id="42",
            channel_kind="forum",
        )
        try:
            asyncio.run(
                adapter.process_review_event(
                    object(),
                    Config(llm_provider="vertex"),
                    event,
                    channel,
                    memory=object(),
                )
            )
        finally:
            (
                adapter.handle_event_programmatic,
                adapter.enrich_programmatic_reply,
                adapter.needs_vertex_enrich,
                adapter.schedule_deferred_retry,
                adapter.schedule_qa_archive,
                adapter._schedule_status_if_recorded,
            ) = saved
        self.assertEqual(
            order,
            [
                "program",
                ("send", "程式第一行。"),
                "model",
                ("send", DEFERRED_SUPPLEMENT_NOTICE),
            ],
        )
        self.assertIs(scheduled["channel"], channel)
        self.assertEqual(scheduled["thread_id"], "42")

    def test_forum_enrich_keeps_the_busy_notice_for_json_quota(self) -> None:
        from parking_review import reviewer

        class Boom:
            def generate(self, **kwargs):
                raise Quota()

        saved = reviewer._vertex_client
        reviewer._vertex_client = lambda config: Boom()  # type: ignore[method-assign]
        cite = Citation(pack_version="PACK", commit_sha="abc")
        reply = Reply(text="程式第一行。", citation=cite)
        event = ForumEvent(
            usage=Usage.QUERY,
            content="現況點呀",
            channel_kind="forum",
        )
        memory = OfficialMemory(commit_sha="abc", pack_version="PACK", files={})
        try:
            result = reviewer.enrich_programmatic_reply(
                reply,
                event,
                memory,
                Config(llm_provider="vertex", vertex_project=PRIMARY, vertex_location="global"),
            )
        finally:
            reviewer._vertex_client = saved
        self.assertIn("程式第一行。", result.text)
        self.assertIn(DEFERRED_SUPPLEMENT_NOTICE, result.text)


if __name__ == "__main__":
    unittest.main()
