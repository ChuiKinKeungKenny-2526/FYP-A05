"""Match 查詢／齋討論 questions to official rules already in Git.

This is a retrieval aid, not a second official source. Answer lines stay
short and cite official files or decision ids.
"""

from __future__ import annotations

import re

from parking_review.excerpts import (
    _strip_urls,
    find_items,
    is_live_inventory_question,
    mentioned_item_ids,
    official_item_answer_lines,
)
from parking_review.models import OfficialMemory
from parking_review.reply_refs import (
    REF_CONFIRM_PATH,
    REF_INTERIM_HIGH,
    REF_INTERIM_NORMAL,
    REF_SUGGESTION_FORMAT,
    index_markdown,
    latest_section_body,
    resolve_latest_ref,
)

_APPLY = (
    "官方 apply",
    "workflow_dispatch",
    "gcp-apply",
    "自動 apply",
    "自動改正式",
    "自動換映像",
    "自動切流量",
    "合併入 main 會唔會自動",
    "一合併",
    "會唔會自動改正式",
    "會唔會自動換",
    "唔會自動 apply",
    "GCP console",
    "apply.yml",
    "輸入 APPLY",
)

_CONFIRM = (
    "算唔算正式確認",
    "算唔算確認",
    "正式確認要點",
    "打「確認」",
    "打「確認」",
    "打確認",
    "撳讚好",
    "讚好",
    "合 PR",
)

_MEMORY_PLAN = (
    "當官方記憶已經改",
    "當官方記憶已改",
    "就可以當官方記憶",
    "傾完就當官方記憶",
    "Discord 傾偈",
)

_BOT = (
    "審查機械人可唔可以確認",
    "第一線可唔可以確認",
    "可唔可以確認官方記憶",
    "寫入產品雲",
    "寫入產品雲端",
)

_HOWTO = (
    "點樣實作",
    "產品點樣實作",
    "產品基線",
    "App 點",
    "點樣做 App",
)

HIGH_RISK_LINE = (
    "高風險（未確認前唔入產品 main）包括：資料攝取／排程；密鑰；"
    "Artifact Registry hkparking；正式 Cloud Run 映像、流量或修訂；"
    "會破壞 API 或已拍板架構嘅改動；密鑰抹除類。改動細唔等於低風險。"
)

APPLY_LINE = (
    "唔會自動改。把程式推上 GitHub 或合併入產品 main，都唔會自動 apply。"
    "正式套用只可以由產品倉 main 以 workflow_dispatch 觸發 apply.yml，"
    "confirm 必須正好輸入 APPLY，再經 GitHub Environment gcp-apply 批准。"
    "唔好喺 GCP console 直接改正式雲。"
)

MEMORY_LINE = (
    "唔係。Discord 傾偈同機械人回覆都唔係官方記憶。"
    "官方記憶只喺檢測倉 Git 嘅已拍板文件同現況板。"
)

BOT_LINE = (
    "唔可以。第一線唔可以確認、唔可以寫已拍板正文，亦唔寫入產品雲端專案。"
)

UNCERTAIN_POLICY_LINE = (
    "唔肯定、題目太開放、或官方文件未寫到時，應答「未能準確回答」，"
    "講明缺咗邊樣或請對方收窄；唔好估，亦唔好當確認。"
)

BOARD_VS_CONFIRMED_LINE = (
    "已拍板正文係確認後嘅官方記憶正文；現況板（待確認／ALIGN／Demo）係進度板，"
    "唔等於已拍板。兩邊都喺檢測倉 Git，但確認同改已拍板正文仍然只有指定確認人。"
)

PACK_VERSION_POLICY_LINE = (
    "唔會自動升 pack_version。升版本同改硬規則只可以由指定確認人改 `jiance檢測倉/PACK.md` 並合併官方記憶 PR；機械人精煉包日期戳寫入唔會升版本、唔改硬規則。"
)

PACK_STAMP_LINE = (
    "精煉包日期戳寫入已上線：機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳"
    "（pack-meta `issued_on` 同正文「現行版本」括號日期）嘅產品倉 pull request；"
    "日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 pack_version；"
    "硬規則同 required_files 唔改。指定確認人合併之後先至算寫入；"
    "機械人仍然拒絕推 main、拒絕合併。"
)


HOWTO_LINE = "產品點樣實作，請直接睇產品倉官方文件，唔好用舊對話改寫產品基線。"

NOT_ONLINE_FEATURES_LINE = (
    "自動 @、夜間品質審查、第一線重調而家未有運行；唔好寫成已經上線。"
    "已拍板正文（DISCORD_USAGE／HARNESS／MASTER_DESIGN）都係咁寫。"
)

VACANCY_PATH_MARKER = "空位資料路徑"

PACK_STATED_FACTS_INSTRUCTION = (
    "精煉包硬規則或補充已經寫明嘅事實，可以直接講，已足夠；"
    "唔好因為手頭仲欠 MASTER_DESIGN.md 或產品倉長文就留空，"
    "亦唔好等嗰啲長文先至講已附上嘅精煉包補充。"
)


def _has_any(text: str, needles: tuple[str, ...]) -> bool:
    blob = text or ""
    return any(n in blob for n in needles)


asks_live_inventory = is_live_inventory_question


def asks_apply(text: str) -> bool:
    blob = text or ""
    if "官方 apply" in blob or "workflow_dispatch" in blob or "gcp-apply" in blob:
        return True
    if "apply.yml" in blob or "輸入 APPLY" in blob or "GCP console" in blob:
        return True
    if "自動 apply" in blob or "自動改正式" in blob or "自動換映像" in blob:
        return True
    if "會唔會自動" in blob and any(
        k in blob for k in ("合併", "映像", "流量", "正式雲", "apply", "Cloud Run")
    ):
        return True
    if "先入 GitHub" in blob and "apply" in blob.lower():
        return True
    if "所有雲端改動都要先入 GitHub" in blob:
        return True
    if "已經自動 apply" in blob or "自動 apply 咗" in blob:
        return True
    if any(k in blob for k in ("會唔會一齊更新", "會唔會跟住更新", "會唔會一齊改")) and any(
        k in blob for k in ("正式雲", "Cloud Run", "映像", "流量")
    ):
        return True
    if ("CI 綠" in blob or "CI綠" in blob) and any(k in blob for k in ("正式雲", "合咗", "合併")):
        return True
    return False


def asks_confirm_button(text: str) -> bool:
    """Discord 確認掣用途／手續 — not a product API dump."""
    blob = text or ""
    if "確認掣" not in blob:
        return False
    # Any question naming 確認掣 is about the return-flow control, not App commit API.
    return True


def asks_status_writer_howto(text: str) -> bool:
    """How to open the 待確認／ALIGN narrow-path writer — not a board inventory dump.

    Inventory questions like「而家有冇待確認項」stay on asks_board_status.
    Online／poller questions stay on asks_align_online.
    """
    blob = text or ""
    # Poller／上線問句先行，唔好搶去手續答。
    if asks_align_online(blob):
        return False
    writer = any(
        k in blob
        for k in (
            "待確認寫入",
            "ALIGN 寫入",
            "ALIGN寫入",
            "狀態欄寫入",
            "Narrow path",
            "narrow path",
            "窄路寫入",
        )
    )
    if not writer:
        # 「ALIGN … 點樣開 PR」without the 寫入 word still means the writer path
        # when paired with howto + ALIGN, but not bare「ALIGN-001 係乜」.
        if "ALIGN" in blob and any(
            k in blob for k in ("點樣開 PR", "點開 PR", "點樣開PR", "Narrow", "窄路")
        ):
            writer = True
        elif "待確認" in blob and any(
            k in blob for k in ("寫入點", "點寫入", "點樣寫", "點做", "手續")
        ):
            # 「待確認寫入點做」already covered; 「待確認點寫入」too.
            writer = True
    if not writer:
        return False
    howto = any(
        k in blob
        for k in (
            "點做",
            "點樣",
            "點寫",
            "點入",
            "點開",
            "開 PR",
            "開PR",
            "手續",
            "點樣開",
            "要點",
            "Narrow",
            "窄路",
        )
    )
    return howto


def asks_confirm_path(text: str) -> bool:
    blob = text or ""
    lower = blob.lower()
    if asks_confirm_button(blob) or asks_status_writer_howto(blob):
        return True
    if any(
        k in blob
        for k in (
            "確認要點做",
            "確認點做",
            "正式確認要點",
            "再經檢測倉",
            "唔使再經檢測倉",
            "先算正式確認",
            "要點樣先算",
            "點樣先算確認",
            "點先算正式確認",
            "確認路徑",
            "確認路徑 v",
        )
    ):
        return True
    # Structural procedure question: 可唔可以＋合／合併／自己合／開官方記憶 PR
    # 唔當授權；排除「可唔可以合埋／合理」產品討論。
    if re.search(
        r"可[唔不]可以(?:自己)?"
        r"(?:合(?!埋|理)|合併)"
        r"(?:\s*(?:PR|呢張|官方記憶))?"
        r"\s*[？?！!。．]*\s*$",
        blob,
        re.I,
    ):
        return True
    if re.search(r"可[唔不]可以合\s*(PR|呢張|官方記憶)", blob, re.I):
        return True
    if re.search(
        r"可[唔不]可以(?:自己)?合(?:一張)?(?:官方記憶|記憶)?\s*PR",
        blob,
        re.I,
    ):
        return True
    if re.search(r"可[唔不]可以(?:自己)?開(?:一張)?(?:官方記憶|記憶)\s*PR", blob, re.I):
        return True
    # Howto / who / 手續 about confirm-merge (broader than 可唔可以＋合).
    # Keep product discussion「可唔可以合埋／合理」out via earlier exclusions + 合埋 guard.
    if re.search(r"可[唔不]可以合(?:埋|理)", blob):
        pass
    elif re.search(
        r"(?:"
        r"確認手續|正式確認要經|"
        r"點先可以合|"
        r"邊個先?(?:可以)?合|"
        r"合\s*PR\s*要點|"
        r"要點(?:做|樣)?\s*合\s*PR|"
        r"點樣合\s*PR|"
        r"點樣先算(?:正式)?確認|"
        r"邊個.*(?:確認|合併)|"
        r"高風險(?:更新)?.*(?:等邊個|邊個確認|要等邊)|"
        r"(?:等邊個|邊個確認).*(?:高風險)"
        r")",
        blob,
        re.I,
    ):
        return True
    elif re.search(
        r"(?:要點(?:做|樣)?|點樣|點做|點先|邊個|邊位|邊人|手續|經邊|係點)",
        blob,
    ) and re.search(r"(?:合\s*PR|合併|確認路徑|正式確認|合入\s*main)", blob, re.I):
        return True
    if any(
        k in lower
        for k in ("how to confirm", "how do i confirm", "how does confirmation", "confirmation path")
    ):
        return True
    if asks_bot_limits(blob) and "正式確認要點" not in blob and "算唔算正式確認" not in blob:
        # 「機械人可唔可以確認」is the bot-limits question unless also asking the human path.
        if "打「確認」" not in blob and "讚好" not in blob and "合 PR" not in blob:
            return False
    return _has_any(blob, _CONFIRM)


def asks_suggestion_format(text: str) -> bool:
    """True when the classmate asks how a suggestion should be written."""
    blob = text or ""
    if any(
        k in blob
        for k in (
            "建議格式",
            "建議要點寫",
            "建議點寫",
            "點樣寫建議",
            "點樣交建議",
            "點樣提交改動建議",
            "點樣提交建議",
            "提交改動建議",
            "提交建議要寫",
            "改動建議要寫",
            "改動建議點寫",
            "建議兩個來源",
            "可行性初探要點寫",
            "可行性初探點寫",
        )
    ):
        return True
    return "建議" in blob and any(k in blob for k in ("格式", "要寫邊", "點寫", "欄位", "點樣提交", "提交"))


def asks_interim_limits(text: str) -> bool:
    """True when the classmate asks what the interim limits allow."""
    blob = text or ""
    if "暫行限制" in blob or "只准做呢幾項" in blob:
        return True
    return "暫行指引" in blob and any(k in blob for k in ("可以做", "做咩", "邊啲", "限制", "點寫"))


def _interim_targets(text: str) -> list[str]:
    blob = text or ""
    high = "暫行限制-高風險" in blob or "高風險" in blob or "最高風險" in blob
    normal = "暫行限制-普通" in blob or ("普通" in blob and "高風險" not in blob)
    if not high and not normal:
        return [REF_INTERIM_HIGH, REF_INTERIM_NORMAL]
    chosen: list[str] = []
    if high:
        chosen.append(REF_INTERIM_HIGH)
    if normal:
        chosen.append(REF_INTERIM_NORMAL)
    return chosen


def quote_latest_section(memory: OfficialMemory, number: str) -> str:
    """Quote the loaded latest section. No second summary kept in code."""
    md = index_markdown(memory)
    body = latest_section_body(md, number)
    label = resolve_latest_ref(number, md) or number
    if body:
        return f"{label}：\n{body}"
    return f"今次未讀到引用索引入面嘅{number}最新節，所以未另抄步驟。"


def asks_memory_plan(text: str) -> bool:
    blob = text or ""
    if "Firestore" in blob or "第二真相" in blob or "第二個官方" in blob:
        return False
    if "已拍板" in blob and any(k in blob for k in ("論壇", "傾完", "同意", "等於已拍板", "就等於")):
        return True
    if "官方記憶" not in blob:
        return False
    # 「官方記憶而家放邊」— location, not a product-status dump.
    if any(k in blob for k in ("放邊", "喺邊", "放喺", "住喺邊", "而家放", "放喺邊")):
        return True
    return _has_any(blob, _MEMORY_PLAN) or (
        "Discord" in blob and any(k in blob for k in ("官方記憶", "已改", "傾完"))
    )


def asks_bot_limits(text: str) -> bool:
    blob = text or ""
    if "寫入產品雲" in blob or "寫入產品雲端" in blob:
        return True
    botish = any(k in blob for k in ("審查機械人", "第一線", "機械人"))
    # 「指定確認人…算唔算正式確認」is confirm-path, not bot-limits.
    confirm_pathish = any(
        k in blob for k in ("算唔算正式確認", "點樣先算", "確認路徑", "打「確認」算唔算")
    )
    if botish and "確認" in blob and not confirm_pathish:
        return True
    # Capability / forbid list: what the first-line bot must not do.
    if botish and any(
        k in blob
        for k in (
            "唔可以做",
            "有咩唔可以",
            "唔准",
            "有咩限制",
            "限制係",
            "做唔到",
            "唔可以寫",
            "唔可以合",
            "唔可以確認",
            "唔可以合併",
        )
    ):
        return True
    return "可唔可以確認官方記憶" in blob


def asks_uncertain_reply_policy(text: str) -> bool:
    """Meta ask: what to answer when unsure / imprecise — not a product fact dump."""
    blob = text or ""
    if not any(k in blob for k in ("唔肯定", "未能準確", "唔夠精準", "太開放")):
        return False
    return any(
        k in blob
        for k in ("應該點答", "點答", "點處理", "應該點", "要點答", "點樣答", "點回")
    )


def asks_board_vs_confirmed(text: str) -> bool:
    """Which is authoritative: 現況板 vs 已拍板正文 — not a board inventory dump."""
    blob = text or ""
    if "現況板" not in blob:
        return False
    if not any(k in blob for k in ("已拍板", "已拍板正文", "拍板正文")):
        return False
    return any(
        k in blob
        for k in ("邊個先算", "邊份先算", "邊個係", "邊份係", "先算官方", "邊個官方", "邊個先")
    )


def is_check_link_offering(text: str) -> bool:
    """True when the message is mainly offering a product CI/PR URL (follow-up paste)."""
    blob = (text or "").strip()
    if not blob:
        return False
    cleaned = re.sub(
        r"^(?:呢個\s*)?(?:run|CI|PR|檢查|連結|呢條)?\s*[：:：]?\s*",
        "",
        blob,
        flags=re.I,
    ).strip()
    url_re = re.compile(
        r"https://github\.com/ChuiKinKeungKenny-2526/FYP-A05/(?:actions/runs|pull)/\d+",
        re.I,
    )
    m = url_re.search(cleaned)
    if not m:
        return False
    remainder = (cleaned[: m.start()] + cleaned[m.end() :]).strip(" \t\n\r.,;；。！!？?")
    if len(remainder) > 24:
        return False
    return True


def asks_high_risk_list(text: str) -> bool:
    blob = text or ""
    if "高風險" not in blob:
        return False
    if any(
        k in blob
        for k in (
            "包括",
            "邊啲",
            "邊幾類",
            "有邊類",
            "清單",
            "未確認前唔入",
            "高風險係",
            "高風險有咩",
            "高風險有邊",
            "有邊幾類",
            "有幾類",
            "邊幾種",
        )
    ):
        return True
    # 「高風險更新仲要等邊個」係確認路徑／等人題，唔係類別清單。
    if re.search(r"(?:等邊個|邊個確認|要等邊)", blob):
        return False
    short = blob.strip().rstrip("？?。!！")
    return short in {"高風險", "高風險係", "高風險呢"}


def asks_not_online_features(text: str) -> bool:
    """True when asking whether auto-@ / night QA / first-line retrain are live."""
    blob = text or ""
    return any(
        k in blob
        for k in (
            "自動 @",
            "自動@",
            "夜間品質審查",
            "第一線重調",
            "夜間審查",
        )
    )


def asks_firestore_truth(text: str) -> bool:
    blob = text or ""
    if "Firestore" in blob:
        return True
    return "第二真相" in blob or "第二個官方真相" in blob or "第二個官方" in blob


def asks_product_howto(text: str) -> bool:
    blob = text or ""
    if asks_apply(blob) or asks_confirm_path(blob) or asks_bot_limits(blob) or asks_high_risk_list(blob):
        return False
    if asks_vacancy_ingest(blob):
        return False
    hit = _has_any(blob, _HOWTO) or any(
        k in blob.lower() for k in ("how to implement", "how is it implemented", "how to build")
    )
    if not hit:
        return False
    # Inventory questions must not be answered by the implementation pointer alone.
    from parking_review.product_facts import asks_fact_sheet, explicit_implement_ask

    if asks_fact_sheet(blob) and not explicit_implement_ask(blob):
        return False
    return True


def asks_vacancy_ingest(text: str) -> bool:
    """True when the ask is about vacancy ingest, missing snapshot/manifest, fabrication, or HTTP 503 for those files."""
    blob = text or ""
    if not blob:
        return False
    lower = blob.lower()
    vacancyish = "空位" in blob or "vacancy" in lower
    fileish = any(k in lower for k in ("snapshot", "manifest")) or "快照" in blob or "缺檔" in blob
    vacancy_flow = vacancyish and any(
        k in blob
        for k in (
            "點取得",
            "點流",
            "流入",
            "流去",
            "資料路徑",
            "攝取",
            "ingest",
            "點整",
            "點來",
            "點嚟",
            "點處理",
            "點攞",
            "點樣入",
            "點入",
            "點樣攞",
            "資料點",
        )
    )
    missing_files = fileish and any(
        k in blob for k in ("缺失", "缺少", "唔見", "缺檔", "不見", "編造", "fabricat")
    )
    if "manifest.json" in lower or "缺少 snapshot" in blob or "缺少 manifest" in blob or "缺 snapshot" in blob:
        missing_files = True
    fabricate = "編造" in blob and (vacancyish or fileish or "api" in lower or "API" in blob)
    http_503 = "503" in blob and (vacancyish or fileish or "編造" in blob or "缺檔" in blob)
    return vacancy_flow or missing_files or fabricate or http_503


def official_vacancy_path_paragraph(memory: OfficialMemory) -> str:
    """Official PACK.md / HARNESS.md paragraph, or empty if this snapshot lacks it."""
    for path in ("PACK.md", "HARNESS.md"):
        for raw in (memory.text(path) or "").splitlines():
            line = raw.strip()
            if line.startswith(VACANCY_PATH_MARKER):
                return line
    return ""


def official_vacancy_503_sentence(memory: OfficialMemory) -> str:
    """Official EDGE_CASES.md sentence under 「API 同已拍板架構」, or empty."""
    text = memory.text("EDGE_CASES.md") or ""
    for raw in text.splitlines():
        line = raw.strip().lstrip("-").strip()
        if "缺少 snapshot" in line and "503" in line and "編造" in line:
            return line
    return ""


def official_vacancy_enrich_block(memory: OfficialMemory, corpus: str) -> str:
    """Attach official vacancy-path and 503 prose for the enrich prompt. Never invents wording."""
    if not asks_vacancy_ingest(corpus):
        return ""
    parts: list[str] = []
    paragraph = official_vacancy_path_paragraph(memory)
    if paragraph:
        parts.append(paragraph)
    sentence = official_vacancy_503_sentence(memory)
    if sentence and sentence not in "\n".join(parts):
        parts.append(sentence)
    if not parts:
        return ""
    return (
        "精煉包補充（官方原文；已寫明嘅事實可以直接講，已足夠，"
        "唔好因為手頭仲欠 MASTER_DESIGN.md 或產品倉長文就留空）：\n"
        + "\n".join(parts)
        + "\n"
        + PACK_STATED_FACTS_INSTRUCTION
    )


def official_rule_answers(memory: OfficialMemory, corpus: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """Return (lines, files, item_ids, refs) for official-rule query matches."""
    lines: list[str] = []
    files: list[str] = []
    item_ids: list[str] = []
    refs: list[str] = []

    def _add_file(path: str) -> None:
        if path not in files:
            files.append(path)

    def _add_item(item_id: str) -> None:
        if item_id not in item_ids:
            item_ids.append(item_id)

    if asks_retired_tag_status(corpus) or asks_retired_forum_howto(corpus):
        lines.append(
            RETIRED_TAGS_STATUS_LINE
            if asks_retired_tag_status(corpus)
            else RETIRED_FORUM_SHELL
        )
        _add_file("DISCORD_USAGE.md")
        _add_file("PACK.md")
        return lines, files, item_ids, refs

    if asks_confirm_path(corpus):
        lines.append(quote_latest_section(memory, REF_CONFIRM_PATH))
        _add_file("REPLY_REFS.md")
        _add_file("HARNESS.md")
        _add_file("PACK.md")
        refs.append(REF_CONFIRM_PATH)

    if asks_suggestion_format(corpus):
        lines.append(quote_latest_section(memory, REF_SUGGESTION_FORMAT))
        _add_file("REPLY_REFS.md")
        refs.append(REF_SUGGESTION_FORMAT)

    if asks_interim_limits(corpus):
        for number in _interim_targets(corpus):
            lines.append(quote_latest_section(memory, number))
            refs.append(number)
        _add_file("REPLY_REFS.md")

    if asks_apply(corpus):
        lines.append(APPLY_LINE)
        _add_file("DECISIONS.md")
        _add_file("PACK.md")
        _add_item("DEC-009")

    if asks_high_risk_list(corpus):
        lines.append(HIGH_RISK_LINE)
        _add_file("PACK.md")

    if asks_memory_plan(corpus):
        lines.append(MEMORY_LINE)
        _add_file("PACK.md")
        _add_file("HARNESS.md")

    if asks_bot_limits(corpus):
        lines.append(BOT_LINE)
        _add_file("DECISIONS.md")
        _add_file("PACK.md")
        _add_item("DEC-004")
        _add_item("DEC-009")

    if asks_uncertain_reply_policy(corpus):
        lines.append(UNCERTAIN_POLICY_LINE)
        _add_file("PACK.md")

    if asks_board_vs_confirmed(corpus):
        lines.append(BOARD_VS_CONFIRMED_LINE)
        _add_file("CURRENT_STATUS.md")
        _add_file("PACK.md")

    if asks_open_forum_post(corpus):
        lines.append(PICK_USAGE)
        _add_file("DISCORD_USAGE.md")

    if asks_where_product_review(corpus):
        lines.append(REVIEW_ON_GITHUB)
        _add_file("DISCORD_USAGE.md")
        _add_file("HARNESS.md")

    if asks_pack_stamp_howto(corpus):
        lines.append(PACK_STAMP_LINE)
        _add_file("PACK.md")
        _add_file("DECISIONS.md")

    if asks_pack_version_policy(corpus):
        lines.append(PACK_VERSION_POLICY_LINE)
        _add_file("PACK.md")
        _add_file("DECISIONS.md")

    if asks_not_online_features(corpus):
        lines.append(NOT_ONLINE_FEATURES_LINE)
        _add_file("DISCORD_USAGE.md")
        _add_file("HARNESS.md")
        _add_file("MASTER_DESIGN.md")

    if asks_firestore_truth(corpus):
        item = memory.item("DEC-014")
        if item is not None:
            what = _strip_urls(item.what).strip() or "見官方檔原文"
            lines.append(f"`DEC-014`：{what}")
        else:
            lines.append(
                "官方記憶只住喺檢測倉 Git。用 Firestore 做第二個官方真相，已被駁回。"
            )
        _add_file("DECISIONS.md")
        _add_item("DEC-014")

    if asks_product_howto(corpus):
        lines.append(HOWTO_LINE)

    if asks_vacancy_ingest(corpus):
        paragraph = official_vacancy_path_paragraph(memory)
        if paragraph:
            lines.append(paragraph)
            _add_file("PACK.md")
            _add_file("HARNESS.md")
        sentence = official_vacancy_503_sentence(memory)
        if sentence:
            _add_file("EDGE_CASES.md")
            if sentence not in "\n".join(lines):
                lines.append(sentence)

    return lines, files, item_ids, refs


def query_item_lines(memory: OfficialMemory, corpus: str) -> list[str]:
    """Official item answers, without misfiring GAP-003 on apply/merge questions."""
    return official_item_answer_lines(memory, corpus)


def enrich_official_excerpts(memory: OfficialMemory, corpus: str, limit: int = 4) -> str:
    """Short official excerpts for model supplement. Never invent live cloud values."""
    wanted = list(mentioned_item_ids(corpus))
    _, _, rule_ids, _ = official_rule_answers(memory, corpus)
    for item_id in rule_ids:
        if item_id not in wanted:
            wanted.append(item_id)
    if asks_live_inventory(corpus) and "GAP-003" not in wanted:
        wanted.append("GAP-003")
    for item in find_items(memory, corpus, limit=limit):
        if item.id not in wanted:
            wanted.append(item.id)
        if len(wanted) >= limit + 2:
            break
    lines: list[str] = []
    for item_id in wanted[: limit + 2]:
        item = memory.item(item_id)
        if item is None:
            continue
        what = _strip_urls(item.what).strip() or "見官方檔原文"
        lines.append(f"{item.id}：{what}")
    chunks: list[str] = []
    if lines:
        chunks.append(
            "可用嘅官方紀錄摘錄（只可根據呢啲同程式回覆判斷，唔好發明即時雲端數值，"
            "亦唔好用過時結語代替現況板）：\n" + "\n".join(lines)
        )
    vacancy_block = official_vacancy_enrich_block(memory, corpus)
    if vacancy_block:
        chunks.append(vacancy_block)
    return "\n\n".join(chunks)

def asks_align_online(text: str) -> bool:
    """True when asking whether ALIGN / status-board writer is already live."""
    blob = text or ""
    if "ALIGN" not in blob and "狀態欄寫入" not in blob and "狀態欄" not in blob:
        return False
    return any(
        k in blob
        for k in (
            "係咪已經上線",
            "係咪上線",
            "有冇開",
            "有沒有開",
            "已經上線",
            "已上線",
            "而家係咪",
            "poller",
            "邊句先啱",
            "有冇分別",
            "文件寫法",
        )
    )


def asks_format_vs_official(text: str) -> bool:
    """True when asking whether format examples / 格式總表 outrank official docs."""
    blob = text or ""
    # 「另開格式總表當官方」— no second baseline.
    if "格式總表" in blob and any(
        k in blob for k in ("官方", "另開", "第二", "當官方", "可唔可以")
    ):
        return True
    if "格式例子" not in blob and "格式範例" not in blob:
        return False
    return any(
        k in blob
        for k in (
            "官方",
            "USER_FUNCTIONS",
            "邊份先",
            "先係官方",
            "優先",
            "第二",
            "功能總表",
            "功能表",
        )
    )

def asks_reply_refs_role(text: str) -> bool:
    """True when asking whether REPLY_REFS 最新版 is a feature table."""
    blob = text or ""
    if "REPLY_REFS" not in blob and "回覆索引" not in blob:
        return False
    return any(
        k in blob
        for k in ("最新版", "功能總表", "總表", "目錄", "係咪", "是不是", "完整")
    )


# Forum check questions. Full GitHub URLs are required; a bare number is not a link.
# These sentences are the programmatic shell. They cite DISCORD_USAGE / HARNESS.

BRANCH_NOT_CURRENT = (
    "檢查通過、但合併被擋，而且原因係分支未跟上 main："
    "呢個係產品倉 main 嘅合併保護，要喺同一張 pull request 更新分支，"
    "唔好另開一張新 pull request。"
)
NEED_FULL_CHECK_URL = (
    "要解釋某次檢查點解失敗，請貼上完整 GitHub Actions run URL，"
    "或者完整 pull request URL。淨係一個號碼唔夠。"
)
CHECK_NEXT_STEP = (
    "下一步：先睇產品倉 CI 日誌邊一項失敗，改完仍然對住同一張產品 pull request 更新。"
)
REVIEW_ON_GITHUB = (
    "產品 PR 的審查寫喺該張 pull request 的 GitHub 留言。"
    "審查意見同檢查結果留喺該張 pull request。"
)
OFFICIAL_MEMORY_POINTER = (
    "官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），"
    "亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。"
    "產品改動請開對住產品 main 嘅 pull request；"
    "審查意見同檢查結果留喺該張 pull request。"
)
PICK_USAGE = OFFICIAL_MEMORY_POINTER

_CHECK_FAIL_RE = re.compile(
    r"(?:檢查|CI|workflow|Actions|測試).{0,24}(?:失敗|唔過|過唔到|跑唔過|紅|failed|failure)"
    r"|(?:失敗|唔過|過唔到|跑唔過|紅咗|failed).{0,24}(?:檢查|CI|workflow|Actions|測試)"
    r"|點解.{0,16}(?:失敗|唔過|紅)",
    re.I,
)


def mentions_retired_review(text: str) -> bool:
    """True when the message names the retired review tag, not a current usage."""
    blob = text or ""
    if "請審查、準備入 main" in blob or "請審查、準備入main" in blob:
        return True
    return "請審查" in blob and "標籤" in blob


def mentions_retired_explain(text: str) -> bool:
    """True when the message names the retired check-explanation tag."""
    return "解釋檢查失敗" in (text or "")


def mentions_retired_query(text: str) -> bool:
    """True when the message names the retired 查詢／齋討論 tag."""
    blob = text or ""
    if "查詢／齋討論" in blob or "查詢/齋討論" in blob:
        return True
    return "齋討論" in blob and ("標籤" in blob or "用法" in blob)


def mentions_retired_feasibility(text: str) -> bool:
    """True when the message names the retired 可行性初探 tag."""
    return "可行性初探" in (text or "")


def mentions_retired_suggestion_tag(text: str) -> bool:
    """True when the message names the retired 提交改動建議 tag."""
    return "提交改動建議" in (text or "")


OFFICIAL_MEMORY_FOLDER_URL = (
    "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉"
)

# Body has no raw github.com URL: apply_index_policy strips non-footer GitHub links.
CURRENT_DISCORD_LINE = (
    "討論去 #計劃討論。要「泊車副駕 測試」答，就 @ 佢，或者回覆佢之前嘅訊息。"
    "各人開自己嘅討論串。#檢查通知 放 CI 失敗短通知。#待確認通知 只限指定確認人。"
)

RETIRED_QUERY_SHELL = CURRENT_DISCORD_LINE + OFFICIAL_MEMORY_POINTER

RETIRED_FORUM_SHELL = CURRENT_DISCORD_LINE + OFFICIAL_MEMORY_POINTER

RETIRED_TAGS_STATUS_LINE = CURRENT_DISCORD_LINE + OFFICIAL_MEMORY_POINTER


def asks_retired_forum_howto(text: str) -> bool:
    """True when asking how to use a retired forum tag."""
    blob = text or ""
    named = (
        mentions_retired_feasibility(blob)
        or mentions_retired_suggestion_tag(blob)
        or mentions_retired_query(blob)
        or mentions_retired_review(blob)
        or mentions_retired_explain(blob)
    )
    if not named:
        return False
    return any(
        k in blob
        for k in ("點寫", "點樣", "開帖", "點開", "用法", "標籤", "要點", "點提交")
    )


def asks_retired_tag_status(text: str) -> bool:
    """True when asking whether a retired forum tag is still an official usage."""
    blob = text or ""
    if not (
        mentions_retired_explain(blob)
        or mentions_retired_review(blob)
        or mentions_retired_query(blob)
        or mentions_retired_feasibility(blob)
        or mentions_retired_suggestion_tag(blob)
    ):
        return False
    return any(
        k in blob
        for k in (
            "仲係咪",
            "仲用",
            "仲有冇",
            "仲有没有",
            "正式用法",
            "標籤",
            "退咗",
            "取消咗",
            "仲係唔係",
            "退役",
        )
    )


def asks_open_forum_post(text: str) -> bool:
    """How to open a Discord forum post / which usage tag to pick."""
    blob = text or ""
    usage_named = any(
        k in blob
        for k in (
            "可行性初探",
            "查詢／齋討論",
            "查詢/齋討論",
            "提交改動建議",
            "齋討論",
            "用法標籤",
        )
    )
    openish = any(k in blob for k in ("開帖", "點開", "點樣開", "用邊個標籤", "揀邊個", "揀咩標籤"))
    return bool(usage_named and openish)


def asks_where_product_review(text: str) -> bool:
    """Where product-PR review comments live — not an OFFICIAL_STATUS dump."""
    blob = text or ""
    if asks_retired_tag_status(blob):
        return False
    if "審查" not in blob:
        return False
    productish = (
        "產品" in blob
        or "PR" in blob
        or "pull request" in blob.lower()
        or "Pull Request" in blob
    )
    if not productish:
        return False
    return any(
        k in blob
        for k in ("寫喺邊", "喺邊", "去邊", "邊度寫", "寫邊", "放邊", "邊度審", "喺邊度")
    )


def asks_pack_version_policy(text: str) -> bool:
    """Whether classmates may bump pack_version — not a version inventory."""
    blob = text or ""
    if "日期戳" in blob:
        return False
    bump = any(
        k in blob
        for k in (
            "升 PACK",
            "升PACK",
            "升 pack_version",
            "升pack_version",
            "升版本",
            "自己升",
            "自動升 pack",
            "自動升PACK",
            "自動升版本",
        )
    )
    if not bump and "pack_version" in blob.lower() and any(
        k in blob for k in ("可唔可以", "會唔會", "自己", "自動升", "升")
    ):
        bump = True
    if not bump:
        return False
    return any(
        k in blob
        for k in ("可唔可以", "會唔會", "自己", "自動", "點樣升", "點升", "PACK", "pack_version", "精煉包")
    )


def asks_pack_stamp_howto(text: str) -> bool:
    """How the PACK date-stamp writer works — not a pack_version inventory."""
    blob = text or ""
    if "日期戳" not in blob:
        return False
    return any(
        k in blob
        for k in ("點寫", "點更新", "點樣", "點入", "點做", "點寫入", "點樣寫", "寫入")
    )


def asks_check_failure(text: str) -> bool:
    """True when the classmate asks why a check failed. A bare number is not enough."""
    blob = text or ""
    # 「解釋檢查失敗」本身含「檢查失敗」字樣；問標籤仲用唔用唔等於問 CI 點解失敗。
    cleaned = blob.replace("解釋檢查失敗", " ").replace("解釋失敗", " ")
    return bool(_CHECK_FAIL_RE.search(cleaned))


def asks_branch_not_current(text: str) -> bool:
    """Green checks blocked because the branch is not up to date. Not a CI failure."""
    blob = text or ""
    lower = blob.lower()
    behind = any(k in blob for k in ("未跟上", "未更新到", "未追", "落後")) or any(
        k in lower
        for k in (
            "not up to date",
            "out of date",
            "behind main",
            "branch is not",
        )
    )
    if not behind:
        return False
    blocked = any(
        k in blob for k in ("合併唔到", "合唔到", "唔俾合併", "合併被擋", "擋住合併", "合併")
    ) or any(k in lower for k in ("cannot merge", "can't merge", "merge blocked", "not mergeable"))
    green = any(k in blob for k in ("全綠", "綠燈", "檢查通過", "CI 綠", "CI綠", "全部通過")) or any(
        k in lower for k in ("all green", "checks passed", "checks are green", "ci passed", "ci is green")
    )
    return bool(behind and (blocked or green))

