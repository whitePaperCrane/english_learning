"""Pure, side-effect-free listening-material recommendation seam.

The module deliberately accepts an inventory supplied by the caller.  It does
not fetch, download, log in, purchase, subscribe, index, or call an echo
engine.  That keeps a recommendation separate from acquiring or practising a
resource.
"""

from __future__ import annotations

import re
from typing import Any, Iterable


REQUEST_PATTERN = re.compile(
    r"推荐.*听力.*(播客|有声书|视频)|recommend.*(podcast|audiobook|video)",
    re.IGNORECASE,
)

SIDE_EFFECTS = {
    "downloaded": False,
    "created_echo_material": False,
    "indexed": False,
    "logged_in": False,
    "purchased": False,
    "subscribed": False,
}

_KIND_GROUPS = {
    "podcast": "podcasts",
    "audiobook": "audiobooks",
    "video": "videos",
}


def is_listening_recommendation_request(request: str) -> bool:
    """Return whether *request* is the one supported high-level entry point."""

    return bool(isinstance(request, str) and REQUEST_PATTERN.search(request))


def recommend_materials(
    request: str,
    *,
    inventory: Iterable[dict[str, Any]],
    learner_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rank caller-provided materials for a listening recommendation.

    The returned structure is presentation-ready but intentionally contains no
    persistence or acquisition instructions.  Evidence is kept in separate
    reading/listening fields so an easy reading experience cannot silently
    upgrade a listening judgement.
    """

    if not is_listening_recommendation_request(request):
        raise ValueError("unsupported request: use a listening recommendation request")

    evidence = learner_evidence or {}
    interests = _as_list(evidence.get("interests"))
    grouped: dict[str, list[dict[str, Any]]] = {
        "podcasts": [],
        "audiobooks": [],
        "videos": [],
    }
    for material in inventory:
        if not isinstance(material, dict):
            continue
        group = _KIND_GROUPS.get(str(material.get("kind", "")).lower())
        if group:
            grouped[group].append(_present(material, interests))

    for group, items in grouped.items():
        items.sort(key=lambda item: (-item["_rank"], item["_order"]))
        for item in items:
            item.pop("_rank", None)
            item.pop("_order", None)

    podcasts = _split(grouped["podcasts"], primary=2, backup=3)
    audiobooks = _split(grouped["audiobooks"], primary=1, backup=2)
    videos = _split(grouped["videos"], primary=1, backup=2)

    all_items = grouped["podcasts"] + grouped["audiobooks"] + grouped["videos"]
    echo_items = [item for item in all_items if item["analysis"]["status"] == "sample_observed"]
    if not echo_items:
        echo_items = [item for item in all_items if item["transcript"] in {"full", "partial"}]
    echo_candidates = _split(echo_items, primary=1, backup=2)

    return {
        "request": request,
        "podcasts": podcasts,
        "audiobooks": audiobooks,
        "videos": videos,
        "echo_candidates": echo_candidates,
        "evidence": _evidence_summary(evidence),
        "side_effects": dict(SIDE_EFFECTS),
    }


def handle_request(
    request: str,
    *,
    inventory: Iterable[dict[str, Any]],
    learner_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Alias used by a Codex-facing adapter for the single high-level entry."""

    return recommend_materials(
        request, inventory=inventory, learner_evidence=learner_evidence
    )


def _present(material: dict[str, Any], interests: list[str]) -> dict[str, Any]:
    sample = material.get("audio_sample")
    transcript = material.get("transcript") or "未知"
    duration = material.get("duration_minutes")
    if duration is None:
        duration = "未知"
    url = material.get("url") or "未知"
    title = material.get("title") or "未知"
    episode = material.get("episode") or "未知"
    tags = {str(tag).lower() for tag in _as_list(material.get("tags"))}
    interest_hits = sum(1 for interest in interests if str(interest).lower() in tags)
    is_free = str(material.get("access", "")).lower() == "free"
    rank = (3 if is_free else 0) + (2 if isinstance(sample, dict) else 0) + interest_hits
    analysis = _analyse_sample(sample)
    purpose = "日常泛听"
    if isinstance(sample, dict):
        purpose += "；可作为回音候选片段（仅推荐，不制作）"
    reason = _reason(is_free=is_free, sample=sample, transcript=transcript)
    return {
        "title": title,
        "episode": episode,
        "entry": url,
        "duration_minutes": duration,
        "transcript": transcript,
        "analysis": analysis,
        "purpose": purpose,
        "reason": reason,
        "story_id": material.get("story_id") or "未知",
        "access": material.get("access") or "未知",
        "_rank": rank,
        "_order": material.get("_order", 0),
    }


def _analyse_sample(sample: Any) -> dict[str, Any]:
    if isinstance(sample, dict):
        observed = {
            key: sample[key]
            for key in ("pace", "linking_reduction", "accent", "speakers", "noise")
            if key in sample
        }
        return {
            "status": "sample_observed",
            "basis": "给定音频样本",
            "sample_seconds": sample.get("seconds", "未知"),
            "observed": observed,
            "note": "只观察给定样本，不外推整集。",
        }
    return {
        "status": "initial_estimate",
        "basis": "文本/简介或库存字段",
        "sample_seconds": 0,
        "observed": {},
        "note": "未提供可分析的音频样本；不声称听过原声。",
    }


def _reason(*, is_free: bool, sample: Any, transcript: str) -> str:
    parts = ["优先使用免费入口" if is_free else "库存中暂无免费入口"]
    parts.append("有音频样本可观察听辨负担" if isinstance(sample, dict) else "目前只能做初估")
    if transcript in {"full", "partial"}:
        parts.append(f"文本可用性：{transcript}")
    else:
        parts.append("文本可用性未知")
    return "；".join(parts) + "。"


def _evidence_summary(evidence: dict[str, Any]) -> dict[str, Any]:
    reading = evidence.get("reading") or {}
    listening = evidence.get("listening") or {}
    reading_experience = reading.get("experience")
    same_story = listening.get("same_story")
    return {
        "reading_difficulty": f"{reading_experience}（自述）" if reading_experience else "未测",
        "listening_difficulty": f"{same_story}（自述）" if same_story else "未测",
        "level_changed": False,
        "note": "阅读与听力分开记录；本次推荐不产生等级判断。",
    }


def _split(items: list[dict[str, Any]], *, primary: int, backup: int) -> dict[str, list[dict[str, Any]]]:
    return {"primary": items[:primary], "backup": items[primary : primary + backup]}


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]
