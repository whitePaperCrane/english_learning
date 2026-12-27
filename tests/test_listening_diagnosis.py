"""Replay the listening acceptance paths with synthetic PCM and a silent player."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

import listening_diagnosis as diagnosis


class ListeningDiagnosisTests(unittest.TestCase):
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
        self.enterContext(patch.multiple(diagnosis, PRIVATE=root, SAMPLES=samples,
                                         EVENTS=self.events, CURRENT=self.current))
        self.player = Mock()
        device = SimpleNamespace(PlaySound=self.player, SND_MEMORY=4, SND_NODEFAULT=2)
        self.enterContext(patch.dict(sys.modules, winsound=device))
        rows = []
        for i, tier in enumerate((2, 2, 1, 3)):
            item = dict(id=f"clip{i}", unfamiliar=True, tier=tier, cuts_ms=[50],
                        points=[["错过火车", "没赶上火车"], ["打给哥哥"]],
                        transcript="Nora missed the train. She called her brother.")
            rows.append(json.dumps(item))
            with wave.open(str(samples / f"clip{i}.wav"), "wb") as audio:
                audio.setparams((1, 2, 8000, 0, "NONE", ""))
                audio.writeframes(b"\x01\x00" * 800)
        (samples / "items.jsonl").write_text("\n".join(rows), encoding="utf-8")
        self.clip = samples / "clip0.wav"

    def read_events(self):
        return list(map(json.loads, self.events.read_text(encoding="utf-8").splitlines()))

    def turn(self, action, answer=""):
        with patch.object(sys, "argv", ["listening_diagnosis.py", action, answer]), \
                patch("builtins.print") as output:
            diagnosis.main(action)
        event = self.read_events()[-1]
        self.assertIn(event["事件ID"], self.current.read_text(encoding="utf-8"))
        return "\n".join(str(call.args[0]) for call in output.call_args_list)

    def test_first_listen_survives_resume_help_and_easier_item(self):
        self.assertNotIn("Nora", self.turn("start"))
        self.assertNotIn("Nora", self.turn("text"))
        before = self.read_events()
        self.turn("answer", "没错过火车")
        self.assertEqual(self.read_events(), before)
        self.turn("answer", "没赶上火车")
        self.turn("pause")
        self.turn("resume")
        self.assertEqual(self.player.call_count, 1)
        for action in ("replay", "groups"):
            self.turn(action)
            self.turn("answer", "错过火车")
        self.assertIn("Nora", self.turn("text"))
        self.assertEqual(self.player.call_count, 3)
        self.turn("answer", "错过火车，打给哥哥")
        self.turn("recognize")
        first, = self.read_events()
        self.assertEqual([s["理解"] for s in first["阶段"]], ["1/2", "1/2", "1/2", "2/2"])
        self.assertEqual([s["重听"] for s in first["阶段"]], [0, 1, 2, 2])
        self.assertNotIn("Nora", self.events.read_text(encoding="utf-8"))
        for action in ("next", "replay", "groups", "text"):
            self.turn(action)
            self.turn("answer", "未理解")
        self.assertIn("词义或句法", self.read_events()[-1]["待验证解释"])
        self.turn("next")
        rows = self.read_events()
        self.assertEqual(first, rows[0])
        self.assertEqual([r["难度"] for r in rows], [2, 2, 1])
        self.assertEqual({r["初始基线"] for r in rows}, {first["事件ID"]})

    def test_two_complete_first_listens_raise_difficulty_without_replay(self):
        for action in ("start", "next"):
            self.turn(action)
            self.turn("answer", "错过火车，打给哥哥")
            before = self.read_events()
            self.turn("replay")
            self.assertEqual(self.read_events(), before)
        self.turn("next")
        self.assertEqual(self.player.call_count, 3)
        self.assertEqual([r["难度"] for r in self.read_events()], [2, 2, 3])

    def test_missing_and_silent_clips_are_not_evidence(self):
        data = self.clip.read_bytes()
        self.clip.unlink()
        with self.assertRaises(ValueError):
            self.turn("start")
        self.clip.write_bytes(data[:44] + bytes(len(data) - 44))
        with self.assertRaises(ValueError):
            self.turn("start")
        self.player.assert_not_called()
        self.assertFalse(self.events.exists())

    def test_device_retry_requires_the_original_audio(self):
        self.turn("start")
        self.turn("inaudible")
        data = self.clip.read_bytes()
        self.clip.write_bytes(data[:-2] + b"\x02\x00")
        with self.assertRaises(ValueError):
            self.turn("retry")
        self.assertEqual(self.read_events()[0]["阶段"][0]["理解"], "未测")
        self.clip.write_bytes(data)
        self.turn("retry")
        event, = self.read_events()
        stage, = event["阶段"]
        self.assertEqual((stage["理解"], stage["重听"]), ("待回答", 0))
        self.assertEqual(self.player.call_count, 2)
