import json
import tempfile
import unittest
from pathlib import Path

from resource_index import REQUIRED_FIELDS, ResourceIndex, public_record


class ResourceIndexTests(unittest.TestCase):
    """Public seam: ResourceIndex.handle/list and public_record sanitisation."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.index_path = self.root / "resources.jsonl"
        self.downloads = []

    def tearDown(self):
        self.temp_dir.cleanup()

    def _manager(self, probe=None):
        return ResourceIndex(
            self.index_path,
            probe=probe,
            downloader=lambda source: self.downloads.append(source) or str(self.root / "downloaded.txt"),
        )

    def _request(self, source):
        return {
            "标题": "合成短文",
            "类型": "文章",
            "来源或本地位置": str(source),
            "文本或字幕": "有",
            "分析范围": "全文",
            "实测或初估": "实测",
            "用途": "阅读",
            "推荐日期": "2026-12-26",
            "理由": "隔离测试材料",
        }

    def test_recommendation_is_read_only(self):
        manager = self._manager()

        result = manager.handle("推荐", self._request("https://example.test/resource"))

        self.assertEqual(result["状态"], "仅推荐")
        self.assertFalse(result["已写入"])
        self.assertFalse(self.index_path.exists())
        self.assertEqual(self.downloads, [])

    def test_unknown_action_is_not_inferred(self):
        manager = self._manager()

        with self.assertRaises(ValueError):
            manager.handle("获取并收录", self._request("https://example.test/resource"))

        self.assertFalse(self.index_path.exists())

    def test_collect_without_source_reports_unknown_and_does_not_write(self):
        manager = self._manager()

        result = manager.handle("收录", {"标题": "没有来源的合成条目"})

        self.assertEqual(result["状态"], "失败")
        self.assertIn("未知", result["原因"])
        self.assertFalse(self.index_path.exists())

    def test_collect_local_indexes_only_requested_item_without_moving_it(self):
        original = self.root / "source.txt"
        original.write_text("synthetic", encoding="utf-8")
        manager = self._manager()
        request = {"来源或本地位置": str(original), "标题": "合成短文"}

        result = manager.handle("收录", request)

        self.assertEqual(result["状态"], "已收录")
        self.assertTrue(result["已写入"])
        self.assertTrue(original.exists())
        records = manager.list()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["来源或本地位置"], str(original))
        self.assertTrue(all(field in records[0] for field in REQUIRED_FIELDS))
        self.assertEqual(records[0]["类型"], "未知")

    def test_duplicate_collect_does_not_acquire_or_duplicate(self):
        original = self.root / "source.txt"
        original.write_text("synthetic", encoding="utf-8")
        manager = self._manager()

        first = manager.handle("收录", self._request(original))
        second = manager.handle("收录", self._request(original))

        self.assertEqual(first["状态"], "已收录")
        self.assertEqual(second["状态"], "已存在")
        self.assertFalse(second["已获取"])
        self.assertEqual(len(manager.list()), 1)
        self.assertEqual(self.downloads, [])

    def test_unreachable_url_reports_failure_without_claiming_acquisition(self):
        manager = self._manager(probe=lambda source: False)
        request = self._request("https://unreachable.invalid/resource")

        result = manager.handle("收录", request)

        self.assertEqual(result["状态"], "失败")
        self.assertIn("不可达", result["原因"])
        self.assertFalse(result["已写入"])
        self.assertFalse(result["已获取"])
        self.assertEqual(manager.list(), [])

    def test_paid_or_login_required_is_an_entry_only(self):
        manager = self._manager(probe=lambda source: True)
        request = self._request("https://example.test/paid")
        request.update({"需登录": True, "费用": "每月 10 元", "替代": "合成免费材料"})

        result = manager.handle("下载", request)

        self.assertEqual(result["状态"], "需本人操作")
        self.assertEqual(result["入口"], request["来源或本地位置"])
        self.assertEqual(result["费用"], "每月 10 元")
        self.assertEqual(result["替代"], "合成免费材料")
        self.assertEqual(self.downloads, [])
        self.assertFalse(self.index_path.exists())

    def test_server_access_gate_does_not_transfer_or_index_material(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        requests = []

        class Gate(BaseHTTPRequestHandler):
            def do_HEAD(self):
                requests.append(self.command)
                self.send_response(int(self.path[1:]))
                self.end_headers()

            do_GET = do_HEAD

            def log_message(self, *args):
                pass

        manager = ResourceIndex(self.index_path)
        with HTTPServer(("127.0.0.1", 0), Gate) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                for code in (401, 402):
                    url = f"http://127.0.0.1:{server.server_port}/{code}"
                    result = manager.handle("下载", self._request(url))
                    self.assertEqual(result["状态"], "需本人操作")
                    self.assertEqual(result["入口"], url)
                    self.assertEqual(result["费用"], "未知")
                    self.assertFalse(result["已获取"])
                    self.assertFalse(self.index_path.exists())
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(requests, ["HEAD", "HEAD"])

    def test_download_is_explicit_and_does_not_implicitly_index(self):
        manager = self._manager(probe=lambda source: True)
        request = self._request("https://example.test/free")

        result = manager.handle("下载", request)

        self.assertEqual(result["状态"], "已获取")
        self.assertTrue(result["已获取"])
        self.assertEqual(self.downloads, [request["来源或本地位置"]])
        self.assertFalse(self.index_path.exists())

    def test_organize_and_new_session_retrieve_indexed_synthetic_resource(self):
        original = self.root / "source.txt"
        original.write_text("synthetic", encoding="utf-8")
        manager = self._manager()
        manager.handle("收录", self._request(original))

        organized = manager.handle("整理", {"类型": "文章"})
        resumed = ResourceIndex(self.index_path).list()

        self.assertEqual(len(organized["资源"]), 1)
        self.assertEqual(len(resumed), 1)
        self.assertEqual(resumed[0]["标题"], "合成短文")

    def test_public_record_removes_local_and_private_locations_without_media(self):
        local = {"标题": "合成", "来源或本地位置": str(self.root / "private.mp3"), "类型": "音频"}
        private = {"标题": "合成", "来源或本地位置": "https://example.test/a?token=secret"}

        public_local = public_record(local)
        public_private = public_record(private)

        self.assertNotIn(str(self.root), json.dumps(public_local, ensure_ascii=False))
        self.assertEqual(public_local["来源或本地位置"], "[本地位置已省略]")
        self.assertEqual(public_private["来源或本地位置"], "[私有链接已省略]")
        self.assertNotIn("媒体", json.dumps(public_local, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
