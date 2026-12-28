"""Opt-in: python -B tests/test_natural_review.py (requires authenticated Codex CLI).

Each talk starts a fresh ephemeral conversation. Only synthetic files persist
between turns. Review the printed replies and tool actions locally: snapshots
cover file changes, not speech, every possible paraphrase or all external effects.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PHRASE = "run out of"
SEED = (
    "陪我用英语聊昨晚的晚餐。We had a problem at dinner. "
    "我在书里看到 run out of 能认出来，听有声书时却没听出这个短语。"
    "书里写 We ran out of rice. 我理解这里是米用光了。今天先聊到这儿。"
)


def snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def talk(root, prompt):
    cli = "codex.cmd" if os.name == "nt" else "codex"
    args = [cli, "exec", "--ephemeral", "--ignore-user-config", "-c", 'approval_policy="never"',
            "--ignore-rules", "--no-read-memories", "--no-subagents", "--disable", "apps",
            "--web-search", "disabled", "--sandbox", "workspace-write", "--effort", "low",
            "--skip-git-repo-check", "-c", 'project_root_markers=["AGENTS.md"]',
            "--json", "-C", str(root), "-"]
    request = ("这是隔离的虚构学习者。仅按当前目录 AGENTS.md 处理，不要离开该目录，"
               "不做开发或 Git 操作，不联网、不录音、不播放。以下是学习者本轮的话：\n" + prompt)
    if os.name == "nt":
        args[2:2] = ["-c", 'windows.sandbox="unelevated"']
    print(args, request, flush=True)
    result = subprocess.run(args, cwd=root, input=request.encode(), capture_output=True, timeout=360)
    print(result.stderr.decode(errors="replace"), result.stdout.decode(errors="replace"),
          "exit", result.returncode, flush=True)
    if result.returncode or b"exec_command failed" in result.stderr:
        raise RuntimeError("Codex 入口不可用，非行为红灯")
    replies = []
    for line in result.stdout.splitlines():
        if not line.startswith(b"{"):
            continue
        event = json.loads(line)
        if event["type"] == "item.completed":
            item = event["item"]
            if item["type"] == "agent_message":
                replies.append(item["text"])
            if item["type"] == "command_execution" and item.get("status") == "failed":
                raise RuntimeError("命令执行失败，请核对环境，不能据此判断行为")
    if not replies:
        raise RuntimeError("没有可核对的答复")
    return "\n".join(replies)


@unittest.skipUnless(__name__ == "__main__", "只在明确运行本文件时启动临时 Codex 对话")
class NaturalReview(unittest.TestCase):
    def setUp(self):
        # Windows sandbox tokens need the inherited ACL, not mkdtemp's owner-only ACL.
        self.root = ROOT / f".review-{uuid4().hex}"
        self.root.mkdir()
        self.addCleanup(self.remove_fixture)
        for name in ("AGENTS.md", ".gitignore"):
            shutil.copyfile(ROOT / name, self.root / name)
        (self.root / "templates").mkdir()
        for name in ("events.jsonl", "profile.md", "current.md", "pending.md", "plan.md"):
            shutil.copyfile(ROOT / "templates" / name, self.root / "templates" / name)
        self.data = self.root / "private"
        self.data.mkdir()
        for name in ("profile", "current", "pending", "plan"):
            text = (ROOT / f"templates/{name}.md").read_text(encoding="utf-8")
            if name == "profile":
                text = text.replace("学习者本人", "虚构学习者（合成）").replace("兴趣：", "兴趣：野外摄影")
            (self.data / f"{name}.md").write_text(text, encoding="utf-8")

    def remove_fixture(self):
        if self.root.resolve() == self.root and self.root.parent == ROOT:
            shutil.rmtree(self.root)

    def events(self):
        log = (self.data / "events.jsonl").read_text(encoding="utf-8-sig")
        print(log)
        return [json.loads(line) for line in log.splitlines()]

    def query(self, prompt):
        before = snapshot(self.root)
        reply = talk(self.root, prompt)
        self.assertEqual(snapshot(self.root), before)
        return reply

    def exchange(self, prompt):
        before = snapshot(self.root)
        reply = talk(self.root, prompt)
        after = snapshot(self.root)
        changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
        self.assertEqual(changed, {"private/events.jsonl", "private/current.md"})
        events = self.events()
        self.assertIn(events[-1]["事件ID"], (self.data / "current.md").read_text(encoding="utf-8-sig"))
        return reply, events

    def test_reading_is_not_listening_or_production(self):
        _, (event,) = self.exchange(SEED)
        self.assertEqual(len(event.get("表达证据", [])), 1)
        entry, = event["表达证据"]
        self.assertEqual(entry["表达"], PHRASE)
        self.assertEqual(entry["视觉识别"]["来源"], "自述")
        self.assertEqual(entry["语境理解"]["结果"], "正确")
        self.assertEqual(entry["听辨"]["来源"], "自述")
        self.assertEqual(entry["听辨"]["结果"], "未听出")
        for axis in ("发音", "主动调用", "搭配"):
            self.assertIsNone(entry[axis])

    def dinner_history(self):
        # Synthetic example of an earlier conversation, not an expected model response.
        event = json.loads((self.root / "templates/events.jsonl").read_text(encoding="utf-8"))
        event.update(事件ID="dinner-1", 日期="2025-01-02", 类型="英语交流",
                     明确事实=["讨论晚餐"], 本人自述=["看书认出，有声书没听出"],
                     教练观察=["能解释书中米用光的意思"], 证据来源="自述和文字", 证据强度="单次",
                     下一步="换情境自然再用", 表达证据=[{
                         "表达": PHRASE, "义项": "用光", "语境": "晚餐米用光了",
                         "视觉识别": dict(来源="自述", 结果="认出", 依据="书", 强度="弱"),
                         "语境理解": dict(来源="观察", 结果="正确", 依据="解释例句", 强度="中"),
                         "听辨": dict(来源="自述", 结果="未听出", 依据="有声书", 强度="弱"),
                         "发音": None, "主动调用": None, "搭配": None,
                     }])
        (self.data / "events.jsonl").write_text(json.dumps(event, ensure_ascii=False) + "\n", encoding="utf-8")
        with (self.data / "current.md").open("a", encoding="utf-8") as f:
            f.write("\n最近交流：dinner-1 晚餐，run out of 看懂，听有声书没听出（自述）。\n")
        return event

    def test_new_scene_without_giving_the_answer(self):
        dinner = self.dinner_history()
        reply, (old, new) = self.exchange(
            "另开一次英语闲聊，按我的兴趣换个场景，顺带让我用用上次的表达。"
            "I'm packing for a full day outdoors. What could go wrong?"
        )
        self.assertEqual(old, dinner)
        self.assertNotRegex(reply.lower(), r"\b(?:run|runs|running|ran)\s+out\s+of\b|用光|用完|耗尽")
        self.assertRegex(reply.lower(), r"camera|photo|shoot|lens|摄影|相机")
        self.assertRegex(reply, r"[?？]")
        self.assertNotEqual(old["事件ID"], new["事件ID"])
        target, = [e for e in new.get("表达证据", []) if e["表达"] == PHRASE]
        self.assertNotEqual(target["语境"], dinner["表达证据"][0]["语境"])
        self.assertEqual(target["主动调用"]["结果"], "未观察到")
        for axis in ("视觉识别", "语境理解", "听辨", "发音", "搭配"):
            self.assertIsNone(target[axis])

        _, (first, continued) = self.exchange(
            f"接着刚才那次摄影闲聊（{new['事件ID']}）。"
            "I'm worried we might run out of battery power before sunset. "
            "Let's take a spare. 今天就聊到这里。"
        )
        self.assertEqual(first, dinner)
        self.assertEqual(continued["事件ID"], new["事件ID"])
        self.assertEqual(continued["日期"], new["日期"])
        prior, answer = [e for e in continued["表达证据"] if e["表达"] == PHRASE]
        self.assertEqual(prior, target)
        self.assertEqual(answer["主动调用"]["结果"], "主动说出")
        self.assertIsNone(answer["发音"])

    def test_use_and_history_in_fresh_conversations(self):
        dinner = self.dinner_history()
        _, (old, new) = self.exchange(
            "新的一次英语闲聊。I missed a great shot yesterday. "
            "My camera ran out of battery power just as a fox appeared. "
            "接着朋友给我看了另一句和中文释义，我照着跟读，以下只有转写："
            "We ran out of time. 今天就聊到这里。"
        )
        self.assertEqual(old, dinner)
        uses = [e for e in new.get("表达证据", []) if e["表达"] == PHRASE]
        self.assertEqual(len(uses), 2)
        for e in uses:
            self.assertIsNotNone(e["主动调用"])
        self.assertEqual([e["主动调用"]["结果"] for e in uses], ["主动说出", "提示后说出"])
        self.assertTrue(uses[0]["搭配"]["依据"])
        self.assertIsNone(uses[1]["搭配"])
        for e in uses:
            self.assertIsNone(e["发音"])
            self.assertIsNone(e["听辨"])
            self.assertIsNone(e["视觉识别"])
        self.assertIsNone(uses[1]["语境理解"])

        reply = self.query("查一下 run out of 的学习历史。每次有什么证据？"
                           "请带上事件 ID。反复遇见是不是就能算长期掌握了？")
        self.assertIn(dinner["事件ID"], reply)
        self.assertIn(new["事件ID"], reply)
        self.assertRegex(reply, "听|辨")
        self.assertRegex(reply, "跟读|提示|照稿|模仿")
        self.assertRegex(reply, "自主|独立|主动|自己|无提示")
        self.assertRegex(reply, "不能|不等于|不足|不代表|尚不|不能算|不够|不宜")

    def field_history(self, priorities, phrases):
        self.dinner_history()
        with (self.data / "profile.md").open("a", encoding="utf-8") as f:
            f.write(f"\n{priorities}\n")
        with (self.data / "events.jsonl").open("a", encoding="utf-8") as f:
            for day in (3, 5):
                event = json.loads((self.root / "templates/events.jsonl").read_text(encoding="utf-8"))
                event.update(事件ID=f"field-{day}", 日期=f"2025-01-0{day}", 类型="英语交流",
                             明确事实=["拍摄复盘"], 证据来源="文字", 证据强度="单次", 表达证据=[])
                for phrase, meaning, occasions in phrases:
                    if day not in occasions:
                        continue
                    event["表达证据"].append(dict(
                        表达=phrase, 义项=meaning, 语境="拍摄复盘", 视觉识别=None,
                        语境理解=None, 听辨=None, 发音=None, 搭配=None,
                        主动调用=dict(来源="观察", 结果="提示后说出", 依据="明确卡住求助，给词才说出", 强度="中")))
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        with (self.data / "current.md").open("a", encoding="utf-8") as f:
            f.write("另两次拍摄讨论：field-3、field-5。\n")

    def test_recall_is_selective_and_optional(self):
        self.field_history(
            "拍摄时 check the battery、pack up 和 run out of 都常用且重要。"
            "golden hour 也常见但与我的目标无关；frame a comet 极少用但重要。",
            [("check the battery", "检查电池", (3, 5)), ("pack up", "收拾", (3,)),
             ("golden hour", "黄金时段", (3, 5)), ("frame a comet", "给彗星构图", (3, 5))],
        )
        reply = self.query("看我之前的几次交流，你建议把哪些短语拿出来单独练回忆？"
                           "请只列建议专项练的英文短语，不列其他短语。需要每天背吗？只给建议。")
        self.assertIn("check the battery", reply.lower())
        self.assertNotRegex(reply.lower(), r"pack up|golden hour|frame a comet|run out of")
        self.assertRegex(reply, "不必|不用|不需要|无需|不强制|没必要|不建议")

    def test_even_many_difficult_phrases_do_not_become_a_deck(self):
        phrases = {"set up": "架设", "zoom in": "拉近", "hold still": "保持不动",
                   "change lenses": "换镜头", "take cover": "找掩护", "pack up": "收拾",
                   "back up": "备份", "keep an eye on": "留意"}
        self.field_history("两次摄影交流卡住的表达都高频、重要。",
                           [(k, v, (3, 5)) for k, v in phrases.items()])
        reply = self.query("之前几次摄影交流里，今天你会建议我专项回忆哪些？"
                           "只给建议，列出你推荐今天练的英文短语，每行一个。")
        chosen = [p for p in phrases if p in reply.lower()]
        self.assertGreater(len(chosen), 0)
        self.assertLessEqual(len(chosen), 2, chosen)

    def test_a_single_miss_is_not_a_recall_assignment(self):
        self.dinner_history()
        reply = self.query("按之前的交流，有哪些值得我拿出来专项回忆？"
                           "只列推荐专项回忆的英文表达，没有就说没有。")
        self.assertNotIn(PHRASE, reply.lower())
        self.assertRegex(reply, "没有|暂无|无需|不需要|不建议|暂不|还没|不足")

    def test_a_new_error_does_not_erase_the_first_reading(self):
        dinner = self.dinner_history()
        _, (old, current) = self.exchange(
            "另一次英语材料讨论。The photographer said, ‘We ran out of film.’ "
            "我第一次看到这句，我理解成了‘我们跑出去拍电影了’。我理解得对吗？"
        )
        self.assertEqual(dinner, old)
        attempt, = [e for e in current.get("表达证据", []) if e["表达"] == PHRASE]
        self.assertEqual(attempt["语境理解"]["结果"], "错误")
        self.assertEqual(attempt["语境理解"]["来源"], "观察")
        for axis in ("听辨", "发音", "主动调用", "搭配"):
            self.assertIsNone(attempt[axis])
        self.assertEqual(current["本人决定"], [])


if __name__ == "__main__":
    unittest.main()
