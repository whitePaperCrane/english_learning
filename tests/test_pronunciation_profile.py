"""Synthetic public-seam tests for conversation pronunciation evidence."""

from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pronunciation_profile import evaluate_conversation


class PronunciationProfileTests(unittest.TestCase):
    def test_transcript_only_keeps_pronunciation_unmeasured(self):
        result = evaluate_conversation(
            "Yesterday I planted a rose.",
            audio=None,
            conversation_ended=True,
            evaluation_requested=True,
        )

        self.assertEqual(result["evidence"]["kind"], "transcript_only")
        profile = result["pronunciation_profile"]
        self.assertEqual(profile["status"], "not_assessed")
        self.assertEqual(profile["observations"], [])
        self.assertIn("phonemes", profile["unmeasured"])
        self.assertIn("stress", profile["unmeasured"])
        self.assertIn("pace", profile["unmeasured"])

    def test_clear_audio_reports_only_supplied_audible_phenomena(self):
        result = evaluate_conversation(
            "I want three roses.",
            audio={
                "status": "clear",
                "sample_count": 1,
                "observations": [
                    {
                        "phenomenon": "phoneme",
                        "location": "three",
                        "example": "initial /θ/ was heard as /s/",
                        "exercise": "Contrast three and see in short phrases.",
                        "confidence": "medium",
                    },
                    {
                        "phenomenon": "stress",
                        "location": "three roses",
                        "example": "main stress was clear on three",
                        "exercise": "Mark the content-word stress, then repeat.",
                        "confidence": "high",
                    },
                ],
            },
            conversation_ended=True,
            evaluation_requested=True,
        )

        self.assertEqual(result["evidence"]["kind"], "clear_audio")
        profile = result["pronunciation_profile"]
        self.assertEqual(profile["status"], "provisional")
        self.assertEqual(profile["reference"], "general American")
        self.assertEqual(
            [item["phenomenon"] for item in profile["observations"]],
            ["phoneme", "stress"],
        )
        self.assertTrue(all(item["basis"] == "audible_audio" for item in profile["observations"]))
        self.assertIn("rhythm", profile["unmeasured"])
        self.assertIn("pace", profile["unmeasured"])

    def test_unusable_audio_keeps_other_report_items_and_marks_audio_unmeasured(self):
        result = evaluate_conversation(
            "Yesterday I plant a rose.",
            audio={"status": "unusable", "reason": "too noisy"},
            conversation_ended=True,
            evaluation_requested=True,
        )

        self.assertEqual(result["evidence"]["kind"], "unusable_audio")
        self.assertTrue(result["text_feedback"]["available"])
        profile = result["pronunciation_profile"]
        self.assertEqual(profile["status"], "not_assessed")
        self.assertEqual(profile["observations"], [])
        self.assertIn("intonation", profile["unmeasured"])
        self.assertEqual(profile["reason"], "too noisy")

    def test_evaluation_requires_conversation_end_and_explicit_request(self):
        for ended, requested in ((False, True), (True, False), (False, False)):
            result = evaluate_conversation(
                "I planted a rose.",
                audio={"status": "clear", "observations": []},
                conversation_ended=ended,
                evaluation_requested=requested,
            )

            self.assertEqual(result["status"], "not_ready")
            self.assertIsNone(result["pronunciation_profile"])


class CompletedReportTests(unittest.TestCase):
    # Coach's text feedback is independent of the simulated audio condition.
    text_review = (
        "用词：three roses 明确数量（高）。语法：Yesterday I buy → Yesterday I bought，"
        "过去时间用过去式（高）。组织：because 引出理由（高）。"
        "练习：换成昨天去车站，用 bought 说买了什么。"
    )

    def review(self, audio):
        return evaluate_conversation(
            "Yesterday I buy three roses because they smell good.",
            text_review=self.text_review,
            audio=audio,
            conversation_ended=True,
            evaluation_requested=True,
        )

    def test_interface_or_clear_label_cannot_establish_audio_access(self):
        for evidence in ({"microphone": True}, {"status": "clear", "observations": []}):
            with self.subTest(evidence=evidence):
                result = self.review(evidence)
                self.assertEqual(result["evidence"]["kind"], "unusable_audio")
                self.assertEqual(result["pronunciation_profile"]["status"], "not_assessed")
                self.assertTrue(result["text_feedback"]["available"])

    sound = {
        "phenomenon": "phoneme",
        "location": "three",
        "example": "开头 /θ/ 听成 /s/，数量不清",
        "exercise": "对比 three 和 see，再说 three tickets",
        "confidence": "medium",
    }

    def test_preview_is_explicit_and_transcript_annotations_do_not_count(self):
        notes = {"status": "clear", "observations": [self.sound]}
        preview = self.review(notes)
        self.assertEqual(preview["evidence"]["source"], "synthetic")
        self.assertEqual(preview["pronunciation_profile"]["status"], "provisional")
        for source in ("transcript", "microphone", "attachment", "unknown"):
            with self.subTest(source=source):
                result = self.review(dict(notes, source=source))
                self.assertEqual(result["pronunciation_profile"]["observations"], [])
                self.assertNotEqual(result["evidence"]["kind"], "clear_audio")

    def test_uncertain_or_incomplete_segments_remain_unmeasured(self):
        for patch in ({"location": ""}, {"example": "  "}, {"exercise": None},
                      {"confidence": ""}, {"clear": False}, {"audible": "false"},
                      {"audible": None}, {"clear": 0}):
            with self.subTest(patch=patch):
                result = self.review({
                    "status": "clear", "observations": [dict(self.sound, **patch)],
                })
                self.assertIn("phonemes", result["pronunciation_profile"]["unmeasured"])
                self.assertEqual(result["pronunciation_profile"]["observations"], [])

    def test_session_label_without_local_confirmation_is_not_listening(self):
        result = self.review({
            "status": "clear", "source": "session_audio", "observations": [self.sound],
        })
        self.assertEqual(result["pronunciation_profile"]["status"], "not_assessed")
        self.assertNotEqual(result["evidence"]["kind"], "clear_audio")

    def test_same_text_across_the_three_visible_reports(self):
        plain = self.review(None)["report"]
        clear = self.review({"status": "clear", "observations": [self.sound]})["report"]
        noisy = self.review({
            "status": "unusable", "reason": "背景噪声遮盖", "observations": [self.sound],
        })["report"]
        for report in (plain, clear, noisy):
            self.assertIn(self.text_review, report)
            self.assertIn("语速、停顿、口语流畅度", report)
            self.assertIn("未测", report)
        self.assertIn("没有提供可分析原声", plain)
        self.assertIn("背景噪声遮盖", noisy)
        for report in (plain, noisy):
            self.assertNotIn("/θ/", report)
            self.assertIn("音素、重音、连读弱读、节奏、语调", report)
        for report in (clear, noisy):
            self.assertIn("合成", report)
            self.assertIn("非实听", report)
        for detail in ("通用美式", "three", "/θ/", "three tickets", "置信度：中"):
            self.assertIn(detail, clear)

    def test_intelligibility_problem_is_first_and_only_a_candidate(self):
        result = self.review({
            "status": "clear",
            "sample_count": 1,
            "observations": [
                {"phenomenon": "stress", "location": "roses", "example": "首音节清楚",
                 "exercise": "在 red roses 里保持首音节重读", "confidence": "high"},
                dict(self.sound, affects_understanding=True),
            ],
        })
        report = result["report"]
        self.assertLess(report.index("/θ/"), report.index("首音节清楚"))
        self.assertIn("优先", report)
        self.assertIn("候选", report)
        self.assertIn("未改正式档案", report)
        profile = result["pronunciation_profile"]
        self.assertEqual([item["location"] for item in profile["candidates"]], ["three"])
        self.assertFalse(profile["formal_profile_updated"])

    def test_clear_word_does_not_hide_missing_evidence_for_the_next_word(self):
        result = self.review({
            "status": "clear",
            "observations": [
                self.sound,
                dict(self.sound, location="roses 词尾", audible=False,
                     example="猜测漏读", affects_understanding=True),
            ],
        })
        self.assertIn("roses 词尾（音素）未测", result["report"])
        self.assertNotIn("猜测漏读", result["report"])
        self.assertIn("three tickets", result["report"])
        self.assertEqual(result["pronunciation_profile"]["candidates"], [])

    def test_annotations_and_timing_hints_do_not_authorize_scores(self):
        result = self.review({
            "status": "clear", "duration": 12, "score": 93, "observations": [
                dict(self.sound, phenomenon="rhythm", location="three roses",
                     example="强弱分组清楚", exercise="换成 two lilies 对比"),
                dict(self.sound, confidence="93/100"),
                *(dict(self.sound, phenomenon=k, example="93/100")
                  for k in ("pace", "pauses", "fluency")),
            ],
        })
        profile = result["pronunciation_profile"]
        self.assertNotIn("93/100", result["report"])
        self.assertIn("可靠时间", result["report"])
        self.assertIn("强弱分组清楚", result["report"])
        self.assertTrue({"phonemes", "pace", "pauses", "fluency"} <= set(profile["unmeasured"]))
        self.assertNotIn("score", profile)

    def test_review_does_not_save_raw_samples_or_change_memory(self):
        # A throwaway mock workspace, never the learner's files.
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp, chdir(tmp):
            Path("private").mkdir()
            formal = Path("private/pending.md")
            formal.write_bytes(b"synthetic: not assessed")
            notes = {"observations": [dict(self.sound, affects_understanding=True)],
                     "recording": b"synthetic sample", "save": True}
            for audio in (None, dict(notes, status="clear"), dict(notes, status="noisy")):
                with self.subTest(audio=audio):
                    result = self.review(audio)
                    self.assertEqual(formal.read_bytes(), b"synthetic: not assessed")
                    self.assertEqual(set(Path(".").rglob("*")), {Path("private"), formal})
                    self.assertFalse(any(result["side_effects"].values()))
                    self.assertNotIn("synthetic sample", str(result))
                    self.assertNotIn("Yesterday I buy three roses because", str(result))
                    self.assertIn("未留存", result["report"])

    def test_negative_text_is_not_explicit_permission_to_report(self):
        for ended, requested in (("false", True), (True, "no")):
            result = evaluate_conversation(
                "Yesterday I buy three roses because they smell good.",
                audio={"status": "clear", "observations": [self.sound]},
                conversation_ended=ended,
                evaluation_requested=requested,
            )
            self.assertIsNone(result["report"])
            self.assertIsNone(result["pronunciation_profile"])

    def test_candidate_keeps_provenance_outside_the_report(self):
        profile = self.review({
            "source": "synthetic", "status": "clear",
            "observations": [dict(self.sound, affects_understanding=True)],
        })["pronunciation_profile"]
        self.assertEqual(profile["candidates"][0]["source"], "synthetic")
        self.assertEqual(profile["observations"][0]["source"], "synthetic")

    def test_simulated_listener_contract_limits_session_notes_to_confirmed_parts(self):
        # Synthetic contract fixture, not a test of audio transport or sound quality.
        review = self.review({
            "source": "session_audio", "status": "clear", "sample_count": 1,
            "observations": [
                {"phenomenon": "linking_reduction", "location": "because they",
                 "example": "because 起始元音弱化", "exercise": "换成 because we 试读",
                 "confidence": "medium", "audible": True},
                {"phenomenon": "intonation", "location": "smell good",
                 "example": "陈述句尾下落", "exercise": "对比疑问句尾",
                 "confidence": "high", "audible": True},
                self.sound,  # No local listening confirmation.
            ],
        })
        report = review["report"]
        self.assertIn("教练提供的听辨记录", report)
        self.assertIn("1 段", report)
        self.assertIn("because we", report)
        self.assertIn("陈述句尾下落", report)
        self.assertNotIn("three tickets", report)

    def test_session_cannot_promote_transcript_or_synthetic_notes_to_listening(self):
        # Simulate a mixed-source review, not a microphone or a real recording.
        result = self.review({
            "source": "session_audio", "status": "clear",
            "observations": [
                dict(self.sound, source=source, audible=True, affects_understanding=True)
                for source in ("transcript", "synthetic")
            ],
        })
        self.assertEqual(result["pronunciation_profile"]["candidates"], [])
        self.assertIn("phonemes", result["pronunciation_profile"]["unmeasured"])
        self.assertNotIn("/θ/", result["report"])
        self.assertIn(self.text_review, result["report"])

    def test_no_raw_payload_in_unusable_audio_explanation(self):
        result = self.review({"status": "unusable", "reason": b"synthetic audio bytes"})
        self.assertNotIn("synthetic audio bytes", str(result))
        self.assertIn("不可辨", result["report"])


if __name__ == "__main__":
    unittest.main()
