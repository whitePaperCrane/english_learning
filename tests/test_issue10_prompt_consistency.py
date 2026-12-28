"""Issue #10 regression: the saved next-step prompt names the chosen tier."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

import listening_diagnosis as diagnosis


class PromptConsistencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        samples = root / "samples"
        samples.mkdir()
        self.events = root / "events.jsonl"
        self.current = root / "current.md"
        for name in ("current", "profile", "pending", "plan"):
            (root / f"{name}.md").write_text("Synthetic only\n", encoding="utf-8")
        self.enterContext(
            patch.multiple(
                diagnosis,
                PRIVATE=root,
                SAMPLES=samples,
                EVENTS=self.events,
                CURRENT=self.current,
            )
        )
        self.player = Mock()
        device = SimpleNamespace(PlaySound=self.player, SND_MEMORY=4, SND_NODEFAULT=2)
        self.enterContext(patch.dict(sys.modules, winsound=device))
        rows = []
        for i in range(2):
            item = dict(
                id=f"clip{i}",
                unfamiliar=True,
                tier=2,
                cuts_ms=[50],
                points=[["错过火车"], ["打给哥哥"]],
                transcript="Nora missed the train. She called her brother.",
            )
            rows.append(json.dumps(item, ensure_ascii=False))
            with wave.open(str(samples / f"clip{i}.wav"), "wb") as audio:
                audio.setparams((1, 2, 8000, 0, "NONE", ""))
                audio.writeframes(b"\x01\x00" * 800)
        (samples / "items.jsonl").write_text("\n".join(rows), encoding="utf-8")

    def turn(self, action, answer=""):
        with patch.object(sys, "argv", ["listening_diagnosis.py", action, answer]):
            diagnosis.main(action)

    def read_events(self):
        return [
            json.loads(line)
            for line in self.events.read_text(encoding="utf-8").splitlines()
        ]

    def test_two_full_same_tier_first_listens_name_harder_next_tier(self):
        self.turn("start")
        self.turn("answer", "错过火车，打给哥哥")
        self.turn("next")
        self.turn("answer", "错过火车，打给哥哥")

        event = self.read_events()[-1]
        self.assertEqual(event["难度"], 2)
        self.assertEqual(event["阶段"][0]["理解"], "2/2")
        self.assertIn("难度 3", event["下一步"])


if __name__ == "__main__":
    unittest.main()
