"""Local Codex bridge to an explicitly selected Echo V2 project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

INDEX = Path(__file__).resolve().parent / "private/echo_tasks.jsonl"


class V2Error(ValueError):
    def __init__(self, kind, reason):
        super().__init__(reason)
        self.kind = kind


def v2(root, op, payload, task=None):
    args = [sys.executable, "-B", "-m", "engine", "v2", op, "--stdin"]
    if task:
        args.extend(["--task", task])
    result = subprocess.run(args, cwd=root, input=json.dumps(payload).encode(), capture_output=True)
    if result.returncode:
        try:
            error = json.loads(result.stderr)
            raise V2Error(error["error"], error["reason"])
        except (json.JSONDecodeError, KeyError, TypeError):
            raise V2Error("ProcessError", f"V2 {op} 退出码 {result.returncode}") from None
    receipt = json.loads(result.stdout)
    if not isinstance(receipt, dict):
        raise V2Error("ReceiptError", f"V2 {op} 未返回任务回执")
    return receipt


def records():
    if not INDEX.exists():
        return []
    return [json.loads(line) for line in INDEX.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def save(rows, row):
    key = row["引擎"], row["任务标识"]
    others = [r for r in rows if (r["引擎"], r["任务标识"]) != key]
    if len(rows) == len(others) + 1 and row in rows:
        return row
    rows = others + [row]
    INDEX.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                     dir=INDEX.parent, delete=False) as out:
        temp = Path(out.name)
        for item in rows:
            print(json.dumps(item, ensure_ascii=False), file=out)
    try:
        os.replace(temp, INDEX)
    finally:
        temp.unlink(missing_ok=True)
    if row not in records():
        raise ValueError("回音索引回读未确认")
    return row


def check_release(root, task, summary):
    # V2 publish places the MP3 in outputs/ and its release audit beside
    # the task under materials/v2/. The preview audit has a different name.
    mp3 = Path(summary["published"])
    if (not re.fullmatch(r"[a-zA-Z0-9_-]+/v[0-9]+", task)
            or not mp3.is_absolute() or mp3.parent != root / "outputs"
            or mp3.suffix.lower() != ".mp3" or mp3.stem.lower().endswith(".preview")):
        raise ValueError("不是该 V2 项目的正式发布位置")
    audit = root / "materials/v2" / task / (mp3.stem + ".audit.json")
    for path in (mp3, audit):
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("成品或审计位置不是项目内的普通文件")
    proof = json.loads(audit.read_text(encoding="utf-8"))
    digest = hashlib.sha256()
    with mp3.open("rb") as audio:
        for chunk in iter(lambda: audio.read(1024 * 1024), b""):
            digest.update(chunk)
    if (not isinstance(proof, dict) or proof.get("task") != task or proof.get("file") != mp3.name
            or not isinstance(proof.get("hearing"), dict) or not proof["hearing"]
            or proof.get("sha256") != digest.hexdigest()
            or (summary.get("decode") or {}).get("sha256") != digest.hexdigest()):
        raise ValueError("发布审计、任务与成品指纹不一致")
    return {"状态": "已发布", "MP3": str(mp3), "审计结果": str(audit),
            "下一步": "可将正式 MP3 交给手机播放器；需要同步时由本人选择，不自动传输"}


def describe(row, summary):
    if summary.get("published"):
        try:
            row.update(check_release(Path(row["引擎"]), row["任务标识"], summary))
        except FileNotFoundError:
            row.update(状态="缺件", 原因="发布 MP3 或发布审计不存在",
                       下一步="补齐成品和审计后重查；未交付成品")
        except (ValueError, TypeError, AttributeError, OSError):
            row.update(状态="失败", 原因="正式成品或发布审计未通过核验",
                       下一步="按 V2 流程核对成品和审计；未交付成品")
    elif summary.get("decode"):
        row.update(状态="预览", 下一步="继续 V2 审阅和发布，预览不是成品")
    else:
        row.update(状态="待审", 下一步="按 V2 流程继续扫描或审阅，未发布成品")
    return row


def start(root, source):
    if not source.is_file() or not ((root / "engine/__main__.py").is_file()
                                    or (root / "engine.py").is_file()):
        raise ValueError("请核对原件和 V2 项目")
    receipt = v2(root, "start", {"source": str(source)})
    row = {"任务标识": receipt["id"], "用途": "回音法", "原件": str(source), "引擎": str(root)}
    return save(records(), describe(row, receipt))


def status(task):
    rows = records()
    chosen = [r for r in rows if task is None or r["任务标识"] == task]
    if len(chosen) != 1:
        return {"状态": "未选定任务", "候选任务": [r["任务标识"] for r in chosen],
                "下一步": "从本地索引选定一个任务后再查询"}
    row = {k: chosen[0][k] for k in ("任务标识", "用途", "原件", "引擎")}
    try:
        receipt = v2(Path(row["引擎"]), "status", {}, row["任务标识"])
        if receipt["id"] != row["任务标识"]:
            raise ValueError("V2 状态与指定任务不一致")
        summary = receipt["summary"]
        if not isinstance(summary, dict):
            raise ValueError("V2 状态缺少摘要")
        if receipt.get("stop"):
            raise ValueError(receipt["stop"])
    except (ValueError, KeyError, OSError) as exc:
        if isinstance(exc, V2Error) and exc.kind == "FileNotFoundError":
            row.update(状态="缺件", 原因="V2 报告引用文件不存在",
                       下一步="检查原件、发布 MP3 与审计结果，补齐后重查；未交付成品")
        else:
            row.update(状态="失败", 原因=str(exc), 下一步="检查 V2 状态错误，修复后重查；未交付成品")
        return save(rows, row)
    return save(rows, describe(row, summary))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("start")
    create.add_argument("root", type=Path)
    create.add_argument("source", type=Path)
    check = commands.add_parser("status")
    check.add_argument("task", nargs="?")
    args = parser.parse_args()
    try:
        row = (start(args.root.resolve(), args.source.resolve())
               if args.action == "start" else status(args.task))
    except (ValueError, KeyError, OSError) as exc:
        print(json.dumps({"状态": "失败", "原因": str(exc),
                          "下一步": "核对 V2 的任务和报错后再处理；未交付成品"}, ensure_ascii=False))
        return 1
    print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
