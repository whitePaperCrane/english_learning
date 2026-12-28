"""Issue #10 contract: listening diagnosis is a Live voice protocol."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = (ROOT / "skills/listening-diagnosis/SKILL.md").read_text(encoding="utf-8")
ACCEPTANCE = (ROOT / "tests/listening-diagnosis.md").read_text(encoding="utf-8")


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


if __name__ == "__main__":
    unittest.main()
