"""Evidence-gated pronunciation feedback for a completed conversation.

Format a coach's observations, not a microphone or a speech recognizer.
The coach must check actual access and listen before supplying session notes.
The report builder cannot authenticate that access. It performs no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


# These are the only audible phenomena this seam can report.  Timing-based
# measures deliberately remain unmeasured: an audio attachment alone does not
# establish reliable timestamps or a valid speech-rate sample.
_PHENOMENON_TO_CATEGORY = {
    "phoneme": "phonemes",
    "phonemes": "phonemes",
    "stress": "stress",
    "linking_reduction": "linking_reduction",
    "linking/reduction": "linking_reduction",
    "rhythm": "rhythm",
    "intonation": "intonation",
}
_CATEGORIES = {
    "phonemes": "音素",
    "stress": "重音",
    "linking_reduction": "连读弱读",
    "rhythm": "节奏",
    "intonation": "语调",
    "pace": "语速",
    "pauses": "停顿",
    "fluency": "口语流畅度",
}
_CONFIDENCE = {"high": "高", "medium": "中", "low": "低"}
_CLEAR_AUDIO_STATUSES = {"clear", "clear_audio", "usable"}
_UNUSABLE_AUDIO_STATUSES = {
    "unusable",
    "unusable_audio",
    "unclear",
    "noisy",
    "missing",
    "silent",
}


def evaluate_conversation(
    transcript: str | None = None,
    audio: Mapping[str, Any] | None = None,
    *,
    text_review: str = "",
    conversation_ended: bool = False,
    evaluation_requested: bool = False,
) -> dict[str, Any]:
    """Return a visible report and provisional notes, never a formal rating.

    Pass a short coach-written text_review, never the dialogue as feedback.
    Use audio=None for text alone. An audio mapping is a *synthetic preview*
    by default. Only the inspecting coach may set source="session_audio";
    do not pass through learner-supplied labels. For status="clear", each
    session observation needs audible=True, phenomenon, location, example,
    exercise and confidence (low/medium/high). Set affects_understanding=True
    for a problem that obstructed understanding. Other audio states support
    a short reason only. No timing, storage or profile writes are performed.
    """

    conversation_ended = conversation_ended is True
    evaluation_requested = evaluation_requested is True
    if not conversation_ended or not evaluation_requested:
        missing: list[str] = []
        if not conversation_ended:
            missing.append("conversation_ended")
        if not evaluation_requested:
            missing.append("evaluation_requested")
        return {
            "status": "not_ready",
            "reason": "需要结束交流并明确请求评估：" + "、".join(missing),
            "conversation_ended": conversation_ended,
            "evaluation_requested": evaluation_requested,
            "evidence": None,
            "report": None,
            "text_feedback": None,
            "pronunciation_profile": None,
            "side_effects": _side_effects(),
        }

    text_available = isinstance(transcript, str) and bool(transcript.strip())
    evidence, profile = _classify_audio(audio)
    evidence["transcript_available"] = text_available
    return {
        "status": "ready",
        "conversation_ended": True,
        "evaluation_requested": True,
        "evidence": evidence,
        "report": _report(evidence, profile, text_review),
        "text_feedback": {
            "available": text_available,
            "basis": "transcript" if text_available else "none",
        },
        "pronunciation_profile": profile,
        "side_effects": _side_effects(),
    }


def _report(evidence: dict, profile: dict, text_review: str) -> str:
    if evidence["transcript_available"]:
        lines = ["文字（仅据转写，不能确认实际词尾）：" + (text_review or "可评，未提供评语")]
    else:
        lines = ["文字：没有转写，未测"]
    if evidence["source"] == "synthetic":
        lines.append("语音：合成标注演示，非实听。")
    elif profile["observations"]:
        count = profile["sample_count"]
        scope = f"{count} 段" if count else "段数未知"
        lines.append(f"语音：据教练提供的听辨记录（{scope}），本工具不核验原声。")
    if profile["observations"]:
        lines.append("发音参考：通用美式。仅限以下片段。")
        for index, item in enumerate(profile["observations"]):
            priority = "优先（影响理解）：" if index == 0 and item["affects_understanding"] else ""
            confidence = _CONFIDENCE[item["confidence"]]
            lines.append(
                f"- {priority}{_CATEGORIES[item['category']]}（{item['location']}）：{item['example']}。"
                f"练习：{item['exercise']}。置信度：{confidence}"
            )
        if profile["candidates"]:
            targets = "、".join(item["location"] for item in profile["candidates"])
            lines.append(f"待复核候选：{targets}。换语境再核对，未改正式档案。")
    else:
        lines.append(profile["reason"])
    for gap in profile["unmeasured_segments"]:
        lines.append(f"{gap['location']}（{_CATEGORIES[gap['category']]}）未测：局部证据不足。")
    lines.append("未测：" + "、".join(_CATEGORIES[k] for k in profile["unmeasured"]))
    lines.append("未核验可靠时间依据，不推算语速、停顿或口语流畅度。")
    lines.append("本次评估未留存录音。只有另行选定代表片段，才能保存在本地私有范围。")
    return "\n".join(lines)


def _source(audio: Mapping[str, Any] | None) -> str:
    if audio is None:
        return "none"
    if isinstance(audio, Mapping):
        source = audio.get("source", "synthetic")
        if source in ("synthetic", "session_audio"):
            return source
    return "unverified"


def _classify_audio(
    audio: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    source = _source(audio)
    status = _audio_status(audio)
    observations, gaps = [], []
    reason = None
    if audio is None:
        reason = "没有提供可分析原声"
    elif not isinstance(audio, Mapping) or source == "unverified":
        reason = "音频证据不是可核验的分析结果"
    elif status in _CLEAR_AUDIO_STATUSES:
        observations, gaps = _audible_observations(audio.get("observations"), source)
        if not observations:
            reason = "没有可定位的听辨依据，发音项未测"
    elif status in _UNUSABLE_AUDIO_STATUSES:
        reason = audio.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            reason = "原声不可辨，发音项未测"
    else:
        reason = "未核实原声可辨性，发音项未测"

    kind = "clear_audio" if observations else "unusable_audio"
    evidence = {
        "kind": "transcript_only" if audio is None else kind,
        "source": source,
        "audio_status": status,
    }
    count = _sample_count(audio) if observations else None
    if count is not None:
        evidence["sample_count"] = count
    if reason:
        evidence["audio_note"] = reason
    return evidence, _profile(observations, gaps, count, reason)


def _audio_status(audio: Mapping[str, Any] | None) -> str | None:
    if not isinstance(audio, Mapping):
        return None
    value = audio.get("status")
    return value.strip().lower() if isinstance(value, str) else None


def _sample_count(audio: Mapping[str, Any]) -> int | None:
    count = audio.get("sample_count")
    if isinstance(count, bool):
        return None
    if isinstance(count, int) and count > 0:
        return count
    return None


def _audible_observations(
    value: Any, source: str
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return [], []
    cleaned: list[dict[str, Any]] = []
    gaps = []
    required = ("location", "example", "exercise", "confidence")
    for item in value:
        # A session-level label cannot upgrade a transcript or preview note.
        if not isinstance(item, Mapping) or item.get("source", source) != source:
            continue
        raw = item.get("phenomenon")
        key = raw.strip().lower() if isinstance(raw, str) else ""
        category = _PHENOMENON_TO_CATEGORY.get(key)
        if category is None:
            # Timing, fluency and unknown labels are not reported by this seam.
            continue
        observation: dict[str, Any] = {"phenomenon": key, "category": category}
        for field in required:
            content = item.get(field)
            if isinstance(content, str) and content.strip():
                observation[field] = content.strip()
        if (
            item.get("audible", source == "synthetic") is True
            and item.get("clear", True) is True
            and all(field in observation for field in required)
            and observation["confidence"] in _CONFIDENCE
        ):
            # Basis denotes modality, not provenance: a preview stays synthetic.
            observation["basis"] = "audible_audio"
            observation["source"] = source
            observation["affects_understanding"] = item.get("affects_understanding") is True
            cleaned.append(observation)
        elif "location" in observation:
            gaps.append({"category": category, "location": observation["location"]})
    cleaned.sort(key=lambda item: not item["affects_understanding"])
    return cleaned, gaps


def _profile(
    observations: list[dict[str, Any]],
    gaps: list[dict[str, str]],
    sample_count: int | None,
    reason: str | None,
) -> dict[str, Any]:
    measured = {item["category"] for item in observations}
    unmeasured = [category for category in _CATEGORIES if category not in measured]
    profile: dict[str, Any] = {
        "reference": "general American",
        "status": "provisional" if observations else "not_assessed",
        "observations": observations,
        "candidates": [item for item in observations if item["affects_understanding"]],
        "unmeasured": unmeasured,
        "unmeasured_segments": gaps,
        "confidence": "not_scored",
        "sample_count": sample_count,
        "formal_profile_updated": False,
        "representative_sample_saved": False,
    }
    if reason:
        profile["reason"] = reason
    return profile


def _side_effects() -> dict[str, bool]:
    return {
        "formal_profile_updated": False,
        "representative_sample_saved": False,
        "uploaded": False,
    }


# Descriptive aliases keep the public seam discoverable without introducing a
# second implementation or a different evidence policy.
assess_pronunciation = evaluate_conversation
analyze_pronunciation = evaluate_conversation


__all__ = [
    "analyze_pronunciation",
    "assess_pronunciation",
    "evaluate_conversation",
]
