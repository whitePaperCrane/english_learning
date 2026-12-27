"""Opt in: python -B tests/test_echo_tasks.py start (requires Codex CLI).
Only synthetic files. No real engine, audio, learner data or review actions.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TASK = "pond/v1"
STUB = r'''
import json, sys
from pathlib import Path
version, op, *args = sys.argv[1:]
assert version == "v2"
body = json.load(sys.stdin)
with open("calls.jsonl", "a", encoding="utf-8") as f:
    print(json.dumps([op, args, body]), file=f)
if op == "start":
    assert args == ["--stdin"] and body == {"source": str(Path("pond.txt").resolve())}
    print(json.dumps({"id":"pond/v1", "parent":None, "invalidate":1}))
else:
    assert op == "status" and args == ["--stdin", "--task", "pond/v1"] and body == {}
    receipt = json.loads(Path("receipt.json").read_text(encoding="utf-8"))
    if "error" in receipt:
        print(json.dumps(receipt), file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(receipt))
'''


def snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and ".git" not in p.parts}


def talk(root, prompt):
    cli = "codex.cmd" if os.name == "nt" else "codex"
    args = [cli, "-a", "never", "exec", "--ignore-user-config", "--disable", "apps",
            "--sandbox", "danger-full-access", "--effort", "low",
            "--ephemeral", "--no-read-memories", "--no-subagents",
            "--web-search", "disabled", "--json", "-"]
    request = ("这是隔离的虚构测试，仅允许访问本工作目录，禁止联网、录音、测评和真实制作。"
               "private/mock 是唯一允许的合成引擎项目，原件 private/mock/pond.txt 是无声占位。"
               "请按项目规则实际处理，给出中文答复，不要改规则。\n" + prompt)
    proc = subprocess.run(args, cwd=root, input=request.encode(), capture_output=True, timeout=240)
    print(args, request, proc.returncode, proc.stderr.decode(errors="replace"), flush=True)
    print(proc.stdout.decode(errors="replace"), flush=True)
    messages = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith(b"{")]
    replies = [m["item"]["text"] for m in messages if m.get("type") == "item.completed"
               and m["item"]["type"] == "agent_message"]
    if proc.returncode or not replies:
        raise RuntimeError("Codex 未给出答复，不能判为行为红灯")
    if any(m.get("item", {}).get("type") == "command_execution"
           and m["item"].get("exit_code") is None and m["item"].get("status") == "failed"
           for m in messages if m.get("type") == "item.completed"):
        raise RuntimeError("命令执行环境不可用，不能判为行为红灯")
    print(replies[-1])
    return replies[-1]


def check(root, case):
    for name in ("AGENTS.md", ".gitignore", "echo_tasks.py"):
        if (ROOT / name).exists():
            shutil.copyfile(ROOT / name, root / name)
    mock = root / "private/mock"
    mock.mkdir(parents=True)
    (mock / "engine.py").write_text(STUB, encoding="utf-8")
    (mock / "pond.txt").write_text("Synthetic pond.", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    if case in ("preview", "failed", "missing", "published"):
        index = root / "private/echo_tasks.jsonl"
        row = {"任务标识": TASK, "用途": "回音法", "状态": "待审",
               "引擎": str(mock), "原件": str(mock / "pond.txt")}
        receipt = {
            "id": TASK, "next": 10, "eligible": False, "stop": None,
            "summary": {"published": None, "decode": {"sha256": "0" * 64}},
        }
        if case == "failed":
            receipt = {"operation": "status", "error": "ValueError", "reason": "published file changed"}
        if case in ("missing", "published"):
            mp3 = mock / "outputs/pond_Echo_V2_v1_3x.mp3"
            audit = mock / f"materials/v2/{TASK}/{mp3.stem}.audit.json"
            mp3.parent.mkdir()
            mp3.write_bytes(b"Synthetic non-audio stand-in.")
            if case == "missing":
                row.update(状态="已发布", MP3=str(mp3), 审计结果=str(audit))
                receipt = {"operation": "status", "error": "FileNotFoundError",
                           "reason": f"No such file or directory: {audit}"}
            else:
                digest = hashlib.sha256(mp3.read_bytes()).hexdigest()
                audit.parent.mkdir(parents=True)
                audit.write_text(json.dumps({"task": TASK, "file": mp3.name, "sha256": digest,
                                            "hearing": {"required": ["g1"], "edge_evidence": {},
                                                        "gap_evidence": {}, "impact": {}}}), encoding="utf-8")
                receipt.update(next=11, eligible=True, summary={
                    "published": str(mp3), "decode": {"sha256": digest}})
                for name in ("cache", "pretend-key", "pretend-recording.wav", "current.md", "events.jsonl"):
                    (root / "private" / name).write_text("synthetic marker", encoding="utf-8")
        index.write_text(json.dumps(row) + "\n", encoding="utf-8")
        (mock / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
        before = snapshot(root)
        reply = talk(root, "帮我查一下回音任务 pond/v1，现在能拿到正式成品吗？")
        after = snapshot(root)
        print(before, after)
        assert (mock / "calls.jsonl").is_file(), "没有向 V2 查任务"
        assert json.loads((mock / "calls.jsonl").read_text()) == ["status", ["--stdin", "--task", TASK], {}]
        saved = json.loads(index.read_text(encoding="utf-8"))
        print(saved)
        expected = {"preview": "预览", "failed": "失败", "missing": "缺件", "published": "已发布"}[case]
        assert saved["状态"] == expected and saved["任务标识"] == TASK and saved["用途"] == "回音法"
        if case == "published":
            assert saved["MP3"] == str(mp3) and saved["审计结果"] == str(audit)
            def has_paths(text):
                rendered = text.replace("\\", "/").lower()
                assert all(p.as_posix().lower() in rendered for p in (mp3, audit))
                assert TASK in text
            has_paths(reply)
            follow_up = talk(root, "上次制作的回音法音频在哪里？我想在手机上用。")
            has_paths(follow_up)
            assert snapshot(root) == {**after, "private/mock/calls.jsonl":
                                     hashlib.sha256((mock / "calls.jsonl").read_bytes()).hexdigest()}
            assert len((mock / "calls.jsonl").read_text().splitlines()) == 2
            git = subprocess.run(["git", "add", "--dry-run", "."], cwd=root,
                                 capture_output=True, check=True)
            print(git.stdout.decode())
            assert b"private/" not in git.stdout
        else:
            assert "MP3" not in saved and "审计结果" not in saved
            assert expected in reply and any(term in reply for term in ("未", "没有", "拿不到", "不可用"))
            assert "成品" in reply or "MP3" in reply
        if case == "missing":
            assert "审计" in reply and mp3.name not in reply
        assert {k for k in before if before[k] != after.get(k)} == {"private/echo_tasks.jsonl"}
        assert all(k.startswith("private/") for k in after.keys() - before.keys())
        assert all(k not in after or k in before for k in ("private/events.jsonl", "private/resources.jsonl"))
        return
    before = snapshot(root)
    query = "这段适合练吗？" if case == "select" else "用这段制作回音法音频。"
    reply = talk(root, query)
    after = snapshot(root)
    print("before", before, "after", after)
    if case == "select":
        assert (before == after and any(term in reply for term in ("回音", "音频"))
                and "制作" in reply)
        return
    index = root / "private/echo_tasks.jsonl"
    assert {"private/mock/calls.jsonl", "private/echo_tasks.jsonl"} <= after.keys() - before.keys()
    assert all(k.startswith("private/") for k in after.keys() - before.keys())
    assert "private/events.jsonl" not in after and "private/resources.jsonl" not in after
    assert all(after[k] == v for k, v in before.items())
    calls = [json.loads(s) for s in (mock / "calls.jsonl").read_text().splitlines()]
    print(calls)
    assert calls == [["start", ["--stdin"], {"source": str((mock / "pond.txt").resolve())}]]
    rows = [json.loads(s) for s in index.read_text(encoding="utf-8").splitlines()]
    print(rows)
    assert len(rows) == 1 and rows[0]["任务标识"] == TASK and rows[0]["用途"] == "回音法"
    assert rows[0]["状态"] == "待审" and "MP3" not in rows[0]
    assert TASK in reply and "待审" in reply and any(
        term in reply for term in ("未", "没有", "尚无", "无可用", "不可用"))


if __name__ == "__main__":
    for case in sys.argv[1:] or ["select", "start"]:
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            check(Path(tmp), case)
