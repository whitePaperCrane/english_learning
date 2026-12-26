import unittest

from listening_recommendation import recommend_materials


SYNTHETIC_INVENTORY = [
    {
        "kind": "podcast",
        "title": "Mystery Signals",
        "episode": "The Missing Map",
        "url": "https://example.test/mystery-signals/missing-map",
        "duration_minutes": 18,
        "access": "free",
        "transcript": "full",
        "story_id": "missing-map",
        "audio_sample": {
            "seconds": 90,
            "pace": "moderate",
            "linking_reduction": "some",
            "accent": "general American",
            "speakers": 2,
            "noise": "low",
        },
    },
    {
        "kind": "podcast",
        "title": "History in Small Pieces",
        "episode": "A City Under Glass",
        "url": "https://example.test/history/glass",
        "duration_minutes": 22,
        "access": "free",
        "transcript": "partial",
        "story_id": "city-under-glass",
        "audio_sample": None,
    },
    {
        "kind": "podcast",
        "title": "Tech Trails",
        "episode": "Signals in Space",
        "url": "https://example.test/tech/signals",
        "duration_minutes": 30,
        "access": "free",
        "transcript": "unknown",
        "story_id": "signals-in-space",
        "audio_sample": None,
    },
    {
        "kind": "audiobook",
        "title": "The Missing Map",
        "episode": "Chapter 1 excerpt",
        "url": "https://example.test/books/missing-map",
        "duration_minutes": 12,
        "access": "free",
        "transcript": "partial",
        "story_id": "missing-map",
        "audio_sample": None,
    },
    {
        "kind": "video",
        "title": "How Maps Remember",
        "episode": None,
        "url": "https://example.test/video/maps",
        "duration_minutes": 9,
        "access": "free",
        "transcript": "full",
        "story_id": "missing-map",
        "audio_sample": None,
    },
]


class ListeningRecommendationContract(unittest.TestCase):
    def test_natural_language_request_returns_small_ranked_groups(self):
        result = recommend_materials(
            "推荐一个适合我听力的播客/有声书/视频",
            inventory=SYNTHETIC_INVENTORY,
            learner_evidence={
                "interests": ["推理", "历史科普", "技术"],
                "reading": {"material": "The Missing Map", "experience": "轻松"},
                "listening": {"same_story": "盲听吃力"},
            },
        )

        self.assertEqual(result["request"], "推荐一个适合我听力的播客/有声书/视频")
        self.assertEqual(len(result["podcasts"]["primary"]), 2)
        self.assertLessEqual(len(result["podcasts"]["backup"]), 3)
        self.assertLessEqual(len(result["audiobooks"]["primary"]), 1)
        self.assertLessEqual(len(result["audiobooks"]["backup"]), 2)
        self.assertLessEqual(len(result["videos"]["primary"]), 1)
        self.assertEqual(result["podcasts"]["primary"][0]["episode"], "The Missing Map")

    def test_reading_and_listening_difficulty_stay_separate(self):
        result = recommend_materials(
            "推荐一个适合我听力的播客/有声书/视频",
            inventory=SYNTHETIC_INVENTORY,
            learner_evidence={
                "reading": {"experience": "轻松"},
                "listening": {"same_story": "盲听吃力"},
            },
        )

        self.assertEqual(result["evidence"]["reading_difficulty"], "轻松（自述）")
        self.assertEqual(result["evidence"]["listening_difficulty"], "盲听吃力（自述）")
        self.assertNotEqual(
            result["evidence"]["reading_difficulty"],
            result["evidence"]["listening_difficulty"],
        )
        self.assertFalse(result["evidence"]["level_changed"])

    def test_audio_sample_scope_and_estimate_boundary_are_visible(self):
        result = recommend_materials(
            "推荐一个适合我听力的播客/有声书/视频",
            inventory=SYNTHETIC_INVENTORY,
            learner_evidence={},
        )

        sampled = result["podcasts"]["primary"][0]
        estimated = result["podcasts"]["primary"][1]
        self.assertEqual(sampled["analysis"]["status"], "sample_observed")
        self.assertEqual(sampled["analysis"]["sample_seconds"], 90)
        self.assertIn("pace", sampled["analysis"]["observed"])
        self.assertEqual(estimated["analysis"]["status"], "initial_estimate")
        self.assertEqual(estimated["analysis"]["basis"], "文本/简介或库存字段")
        self.assertIn("不声称听过原声", estimated["analysis"]["note"])

    def test_recommendation_has_no_download_or_echo_side_effect(self):
        result = recommend_materials(
            "推荐一个适合我听力的播客/有声书/视频",
            inventory=SYNTHETIC_INVENTORY,
            learner_evidence={},
        )

        self.assertEqual(
            result["side_effects"],
            {
                "downloaded": False,
                "created_echo_material": False,
                "indexed": False,
                "logged_in": False,
                "purchased": False,
                "subscribed": False,
            },
        )
        self.assertNotIn("echo_method", result)

    def test_unverified_fields_are_explicitly_unknown(self):
        result = recommend_materials(
            "推荐一个适合我听力的播客/有声书/视频",
            inventory=[{"kind": "podcast", "title": "Unverified", "episode": None}],
            learner_evidence={},
        )

        item = result["podcasts"]["primary"][0]
        self.assertEqual(item["entry"], "未知")
        self.assertEqual(item["duration_minutes"], "未知")
        self.assertEqual(item["transcript"], "未知")
        self.assertEqual(item["story_id"], "未知")
        self.assertEqual(item["access"], "未知")
        self.assertEqual(item["analysis"]["status"], "initial_estimate")

    def test_only_the_listening_request_is_a_supported_entry(self):
        with self.assertRaises(ValueError):
            recommend_materials("今天学什么", inventory=SYNTHETIC_INVENTORY)

    def test_same_story_can_be_linked_without_becoming_new_evidence(self):
        result = recommend_materials(
            "推荐一个适合我听力的播客/有声书/视频",
            inventory=SYNTHETIC_INVENTORY,
            learner_evidence={"reading": {"experience": "轻松"}},
        )

        podcast_story = result["podcasts"]["primary"][0]["story_id"]
        audiobook_story = result["audiobooks"]["primary"][0]["story_id"]
        self.assertEqual(podcast_story, audiobook_story)
        self.assertFalse(result["evidence"]["level_changed"])


if __name__ == "__main__":
    unittest.main()
