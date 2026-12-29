"""Issue #10 contract: listening diagnosis is a Live voice protocol."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = (ROOT / "skills/listening-diagnosis/SKILL.md").read_text(encoding="utf-8")
ACCEPTANCE = (ROOT / "tests/listening-diagnosis.md").read_text(encoding="utf-8")
LIVE_CASES = ACCEPTANCE.partition("## 历史合成夹具")[0]


class LiveListeningProtocolTests(unittest.TestCase):
    def test_skill_names_live_voice_as_primary_and_python_as_fixture(self):
        self.assertIn("GPT Live", SKILL)
        self.assertIn("实时语音", SKILL)
        self.assertIn("历史合成夹具", SKILL)
        self.assertNotIn("在项目根目录运行 `python -B listening_diagnosis.py start`", SKILL)

    def test_protocol_preserves_audio_evidence_boundary(self):
        for phrase in (
            "先原速盲听",
            "中文回答",
            "重听",
            "分语群",
            "看文本",
            "首次盲听不被后续帮助回填",
            "暂停",
            "新会话",
            "不保存原始语音",
            "播放回执",
            "未测",
        ):
            self.assertIn(phrase, SKILL)
        self.assertIn("GPT Live", ACCEPTANCE)
        self.assertIn("listening_diagnosis.py", ACCEPTANCE)
        self.assertIn("历史合成夹具", ACCEPTANCE)

    def test_live_exceptions_have_an_action_and_a_manual_check(self):
        for risk, outcome in (
            ("转写可见", "换陌生段"),
            ("提前泄题", "已提示"),
            ("朗读中断", "续读"),
            ("额外朗读", "混合辅助"),
            ("无声", "未测"),
        ):
            with self.subTest(risk=risk):
                for doc in (SKILL, LIVE_CASES):
                    self.assertTrue(
                        any(risk in line and outcome in line for line in doc.splitlines()),
                        f"{risk} 缺少处置或验收条件：{outcome}",
                    )

    def test_example_separates_independent_prompted_and_cumulative_points(self):
        block = LIVE_CASES.partition("```jsonl\n")[2].partition("\n```")[0]
        rows = [json.loads(line) for line in block.splitlines()]
        self.assertEqual(
            [row["阶段"] for row in rows],
            ["首听", "中性追问", "原速重听", "分语群", "文本"],
        )
        self.assertEqual([row["累计重听"] for row in rows], [0, 0, 1, 2, 2])
        self.assertEqual([row["独立"] for row in rows], [[1], [2], [1], [3], [4]])
        self.assertEqual([row["已提示"] for row in rows], [[], [], [], [5], [5]])
        heard = set()
        for row in rows:
            independent = set(row["独立"])
            self.assertTrue(independent.isdisjoint(row["已提示"]))
            if row["阶段"] != "文本":
                heard.update(independent)
            self.assertEqual(row["累计听辨"], sorted(heard))
            self.assertEqual(row["首听自由复述"], [1])
        for row in rows[2:]:
            self.assertEqual(row["冲突"], [2])
        self.assertEqual(rows[-1]["累计听辨"], [1, 2, 3])

    def test_matched_first_listens_drive_selection_not_assisted_totals(self):
        expected = {
            "全懂、全懂": "3",
            "未全懂、未全懂": "1",
            "未全懂、全懂": "2",
            "全懂、转写暴露": "2",
            "未全懂、过短": "2",
            "未全懂、未测": "2",
        }
        covered = set()
        for line in LIVE_CASES.splitlines():
            cells = [cell.strip() for cell in line.strip("| ").split("|")]
            if cells[0] != "2":
                continue
            _, first, later, reading_a, reading_b = cells
            self.assertIn(first, expected)
            self.assertEqual(reading_a, expected[first])
            self.assertEqual(reading_b, expected[first])
            covered.add((first, later))
        self.assertEqual({first for first, _ in covered}, set(expected))
        self.assertIn(("未全懂、未全懂", "看文本才全懂"), covered)
        self.assertIn(("未全懂、未全懂", "追问后才补齐"), covered)
        for doc in (SKILL, LIVE_CASES):
            self.assertIn("时长", doc)
            self.assertIn("估算", doc)
            self.assertIn("第二遍", doc)
            self.assertIn("初始基线", doc)


if __name__ == "__main__":
    unittest.main()
