"""Local listening turns for Codex. No network, microphone or audio export."""
import hashlib
import io
import json
import re
import sys
import uuid
import wave
from datetime import date
from pathlib import Path

PRIVATE = Path("private")
SAMPLES = PRIVATE / "samples"
EVENTS = PRIVATE / "events.jsonl"
CURRENT = PRIVATE / "current.md"
KIND = "听力诊断"


def local(path):
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("不跟随链接")
    return path


def play(item, groups=False, expected=None):
    import winsound
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", item["id"]):
        raise ValueError("题号无效")
    path = local(SAMPLES / (item["id"] + ".wav"))
    if not path.is_file() or path.stat().st_size > 32 * 1024**2:
        raise ValueError("不是可用短片段")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected and expected != digest:
        raise ValueError("音频已变")
    with wave.open(io.BytesIO(data), "rb") as audio:
        count = audio.getnframes()
        if not 0 < count <= audio.getframerate() * 60 or audio.getsampwidth() != 2:
            raise ValueError("需要一分钟以内的 16 位 PCM")
        frames = audio.readframes(count)
        if len(frames) != count * 2 * audio.getnchannels() or not any(frames):
            raise ValueError("不完整或静音")
    if groups:
        cuts = item["cuts_ms"]
        rate = audio.getframerate()
        width = 2 * audio.getnchannels()
        boundaries = [0] + [ms * rate // 1000 for ms in cuts] + [count]
        if not cuts or any(a >= b for a, b in zip(boundaries, boundaries[1:])):
            raise ValueError("语群时间点无效")
        chunks = [frames[a*width:b*width] for a, b in zip(boundaries, boundaries[1:])]
        if any(not any(chunk) for chunk in chunks):
            raise ValueError("语群静音")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setparams(audio.getparams())
            out.writeframes(bytes(rate * width // 2).join(chunks))
        data = buffer.getvalue()
    winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    print(f"本地播放请求已返回：{count / audio.getframerate():.2f} 秒原音"
          + (f"，{len(chunks)} 个语群，间隔 0.5 秒" if groups else ""))
    return digest


def read(path):
    return local(path).read_text(encoding="utf-8")


def load(path):
    return [json.loads(line) for line in read(path).splitlines() if line.strip()]


def save(events, event, summary):
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in events)
    local(EVENTS).write_text(text, encoding="utf-8")
    if load(EVENTS) != events:
        raise ValueError("事件回读不一致")
    line = f"- 听力诊断（{event['事件ID']}）：{event['下一步']}"
    summary = re.sub(r"(?m)^- 听力诊断（[^\n]*", "", summary).rstrip() + "\n" + line + "\n"
    local(CURRENT).write_text(summary, encoding="utf-8")
    if read(CURRENT) != summary:
        raise ValueError("摘要回读不一致")
    print(event["下一步"])


def complete(stage):
    if stage["理解"] == "待回答":
        return False
    hits, total = stage["理解"].split("/")
    return hits == total


def target(history, items):
    if not history:
        return items[0]["tier"]
    tier = history[-1]["难度"]
    if len(history) >= 2 and history[-2]["难度"] == tier:
        recent = [complete(e["阶段"][0]) for e in history[-2:]]
        if all(recent):
            return tier + 1
        if not any(recent):
            return max(1, tier - 1)
    return tier


def question(event):
    item = next(x for x in load(SAMPLES / "items.jsonl") if x["id"] == event["题号"])
    if fingerprint(item) != event["题面指纹"]:
        raise ValueError("题面已变")
    return item


def fingerprint(item):
    return hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()


def main(action):
    for name in ("profile", "pending", "plan"):
        read(PRIVATE / (name + ".md"))
    summary = read(CURRENT)
    events = load(EVENTS) if local(EVENTS).exists() else []
    history = [e for e in events if e.get("类型") == KIND]
    if not history and action == "resume":
        print("听力未测；补齐音频后可明确开始播放。")
        return
    if history and action in ("pause", "resume"):
        event = history[-1]
        if action == "pause" and not event["下一步"].startswith("已暂停："):
            event["下一步"] = "已暂停：" + event["下一步"]
        if action == "resume":
            event["下一步"] = event["下一步"].removeprefix("已暂停：")
        save(events, event, summary)
        return
    if history and history[-1]["下一步"].startswith("已暂停："):
        print("已暂停，请先续接。")
        return
    if history and action in ("inaudible", "retry"):
        event = history[-1]
        stage = event["阶段"][-1]
        if stage["辅助"] == "文本辅助":
            return
        if action == "inaudible" and stage["理解"] == "待回答":
            stage["理解"] = "未测"
            event["下一步"] = "未听到音频，本阶段未测。设备恢复后可重试本阶段。"
        elif action == "retry" and stage["理解"] == "未测":
            item = question(event)
            play(item, groups=stage["辅助"] == "分语群原速无字幕", expected=event["音频指纹"])
            stage["理解"] = "待回答"
            event["下一步"] = f"{stage['辅助']}，设备重试，不另计重听。请用中文说明理解。"
        else:
            print("请核对当前阶段。")
            return
        save(events, event, summary)
        return
    if history and history[-1]["阶段"][-1]["理解"] == "未测":
        print("本阶段未测，先核对音频。")
        return
    if history and action == "recognize":
        event = history[-1]
        stage = event["阶段"][-1]
        if stage["辅助"] != "文本辅助" or stage["理解"] == "待回答":
            print("先完成文本理解对照。")
            return
        report = "自述：视觉识词，未听辨出该词"
        if report not in event["本人自述"]:
            event["本人自述"].append(report)
        event["待验证解释"] = "可能是连读下的音形对应困难；用陌生短句对照同词单读与连读，分别核对听辨。"
        event["下一步"] = (f"首听 {event['阶段'][0]['理解']}，文本 {stage['理解']}。"
                           + report + "。单题低置信，不定因。" + event["待验证解释"])
        save(events, event, summary)
        return
    if history and action == "text":
        event = history[-1]
        stage = event["阶段"][-1]
        if complete(stage):
            print("已经理解，停止辅助。")
            return
        if stage["辅助"] != "分语群原速无字幕" or stage["理解"] == "待回答":
            print("请先完成分语群听辨并回答。")
            return
        item = question(event)
        text = item["transcript"]
        if not text.strip():
            raise ValueError("缺逐字稿")
        event["阶段"].append({"辅助": "文本辅助", "重听": stage["重听"], "理解": "待回答"})
        event["下一步"] = "文本辅助，未新增播放。请用中文说明看懂了什么。"
        save(events, event, summary)
        print(text)
        return
    if history and action in ("replay", "groups"):
        event = history[-1]
        stage = event["阶段"][-1]
        if complete(stage):
            print("已经理解，停止辅助。")
            return
        if stage["理解"] == "待回答":
            print("先记录这次听到的内容，没听懂也可以。")
            return
        if action == "groups" and stage["辅助"] != "重听原速无字幕":
            print("请先完成原速重听。")
            return
        if action == "replay" and stage["辅助"] in ("分语群原速无字幕", "文本辅助"):
            print("已经分语群，请选择下一步。")
            return
        item = question(event)
        play(item, groups=action == "groups", expected=event["音频指纹"])
        count = stage["重听"] + 1
        mode = "分语群原速无字幕" if action == "groups" else "重听原速无字幕"
        event["阶段"].append({"辅助": mode, "重听": count, "理解": "待回答"})
        event["下一步"] = f"{mode}，累计重听 {count} 次。请用中文说说这次听懂了什么。"
        save(events, event, summary)
        return
    if history and action == "answer":
        event = history[-1]
        stage = event["阶段"][-1]
        if stage["理解"] != "待回答":
            print("本阶段已记录，不覆盖。")
            return
        item = question(event)
        answer = sys.argv[2].strip()
        if not answer:
            raise ValueError("缺少理解回答")
        parts = set(re.split(r"[，,、；;]+", answer))
        hits = [i for i, variants in enumerate(item["points"], 1) if parts.intersection(variants)]
        if answer != "未理解" and not parts.issubset({v for group in item["points"] for v in group}):
            print("未能核准回答，不计分。请澄清理解内容。")
            return
        total = len(item["points"])
        stage.update(理解=f"{len(hits)}/{total}", 命中要点=hits)
        event["教练观察"].append(f"{stage['辅助']}：{stage['理解']} 个要点")
        event["下一步"] = f"{stage['辅助']}：理解 {stage['理解']} 个要点。可暂停或选择帮助。"
        if len(hits) == total:
            event["下一步"] = f"{stage['辅助']}：理解 {stage['理解']}，停止辅助。下次可换同难度陌生片段验证。"
        if stage["辅助"] == "文本辅助":
            event["下一步"] = f"首听 {event['阶段'][0]['理解']}，文本辅助 {stage['理解']}。看懂不等于听懂。"
            if len(hits) < total:
                event["待验证解释"] = "可能是词义或句法负担；下次先核对关键词义，再用同词短句与长句对照理解。"
            else:
                event["待验证解释"] = "可能是语流切分困难；下次用陌生同难度片段对比整段与分语群听辨。"
            event["下一步"] += "单题低置信，不定因。" + event["待验证解释"]
        elif len(hits) == total:
            items = load(SAMPLES / "items.jsonl")
            suggested = target(history, items)
            if suggested != event["难度"]:
                event["下一步"] = (
                    f"{stage['辅助']}：理解 {stage['理解']}，停止辅助。"
                    f"下次可换难度 {suggested} 的陌生片段验证。"
                )
        save(events, event, summary)
        return
    if action != ("next" if history else "start") or (history and history[-1]["阶段"][-1]["理解"] == "待回答"):
        print("未开始新题；请核对当前进度。")
        return
    items = load(SAMPLES / "items.jsonl")
    used = {e["题号"] for e in history}
    choices = [x for x in items if x.get("unfamiliar") is True and x["id"] not in used]
    tier = target(history, choices)
    item = next(x for x in choices if x["tier"] == tier)
    if (type(tier) is not int or tier < 1 or not item["points"]
            or any(not group or not all(isinstance(v, str) and v.strip() for v in group)
                   for group in item["points"])):
        raise ValueError("题面无效")
    digest = play(item)
    event = {"事件ID": uuid.uuid4().hex, "日期": date.today().isoformat(), "类型": KIND,
             "明确事实": ["陌生片段，本地播放请求已返回"], "本人自述": [],
             "教练观察": [], "证据来源": "本地音频及理解回答", "证据强度": "单题，低",
             "待确认判断": [], "本人决定": [], "题号": item["id"], "难度": item["tier"],
             "阶段": [{"辅助": "首次原速无字幕", "重听": 0, "理解": "待回答"}],
             "下一步": "首次原速无字幕，重听 0 次。听完请用中文说说理解了什么。"}
    event["题面指纹"] = fingerprint(item)
    event["音频指纹"] = digest
    event["初始基线"] = history[0]["事件ID"] if history else event["事件ID"]
    event["下一步"] = f"难度 {tier}，" + event["下一步"]
    events.append(event)
    save(events, event, summary)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (OSError, ValueError, TypeError, wave.Error, EOFError, KeyError, IndexError, StopIteration, ImportError, RuntimeError):
        print("本次操作未完成；缺少可用音频或证据时该项未测，不用阅读替代。请核对题组、设备与记录，补齐后继续。")
        sys.exit(1)
