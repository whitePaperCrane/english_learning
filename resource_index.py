"""Small, side-effect-aware resource index used by the #7 conversation seam.

The module deliberately keeps recommendation, download, organise and collect
as separate operations.  Only an explicit collect appends metadata to the
JSONL index; local collect never moves or copies the source file.
"""

from __future__ import annotations

import json
import os
import tempfile
import urllib.parse
from urllib.error import HTTPError
import urllib.request
from pathlib import Path
from typing import Any, Callable


REQUIRED_FIELDS = (
    "标题",
    "类型",
    "来源或本地位置",
    "文本或字幕",
    "分析范围",
    "实测或初估",
    "用途",
    "推荐日期",
    "理由",
)
UNKNOWN = "未知"
_ACTION_NAMES = {
    "推荐": "recommend",
    "recommend": "recommend",
    "下载": "download",
    "download": "download",
    "整理": "organize",
    "organize": "organize",
    "收录": "collect",
    "collect": "collect",
}


def _is_url(value: str) -> bool:
    return urllib.parse.urlsplit(value).scheme.lower() in {"http", "https"}


def _canonical_source(source: str) -> str:
    if _is_url(source):
        parsed = urllib.parse.urlsplit(source)
        return urllib.parse.urlunsplit(
            (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), parsed.query, parsed.fragment)
        )
    return str(Path(source).expanduser().resolve(strict=False))


def _record_from(request: dict[str, Any]) -> dict[str, Any]:
    return {field: request.get(field) or UNKNOWN for field in REQUIRED_FIELDS}


def public_record(record: dict[str, Any]) -> dict[str, Any]:
    """Return metadata safe for a public example, never media or private paths."""

    result = {field: record.get(field, UNKNOWN) for field in REQUIRED_FIELDS}
    source = str(result["来源或本地位置"])
    parsed = urllib.parse.urlsplit(source)
    if source == UNKNOWN:
        return result
    if record.get("私有") or (parsed.scheme in {"http", "https"} and (parsed.query or parsed.fragment)):
        result["来源或本地位置"] = "[私有链接已省略]"
    elif not _is_url(source):
        result["来源或本地位置"] = "[本地位置已省略]"
    return result


class ResourceIndex:
    """Persistent JSONL index with a four-action public interface."""

    def __init__(
        self,
        index_path: str | os.PathLike[str],
        *,
        probe: Callable[[str], bool] | None = None,
        downloader: Callable[[str], str] | None = None,
    ) -> None:
        self.path = Path(index_path)
        self._probe = probe or self._probe_url
        self._downloader = downloader or self._download_url

    def list(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and not self._is_placeholder(value):
                records.append(value)
        return records

    def handle(self, action: str, request: dict[str, Any] | None = None) -> dict[str, Any]:
        """Handle exactly one explicit action without inferring another action."""

        name = _ACTION_NAMES.get(action)
        if name is None:
            raise ValueError(f"未知资源操作: {action}")
        payload = dict(request or {})
        if name == "recommend":
            return {"状态": "仅推荐", "已写入": False, "已获取": False, "资源": _record_from(payload)}
        if name == "organize":
            return {"状态": "已整理", "已写入": False, "已获取": False, "资源": self._filter(payload)}
        if name == "download":
            return self._download(payload)
        return self._collect(payload)

    def _collect(self, request: dict[str, Any]) -> dict[str, Any]:
        source = self._source(request)
        if not source:
            return self._failure("来源或本地位置未知")
        if self._has_source(source):
            return {"状态": "已存在", "已写入": False, "已获取": False, "来源或本地位置": source}
        access = self._access_result(request, source)
        if access is not None:
            return access
        if _is_url(source):
            failure = self._probe_failure(request, source)
            if failure:
                return failure
        elif not Path(source).expanduser().exists():
            return self._failure("本地位置不存在", source=source)
        record = _record_from(request)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        return {"状态": "已收录", "已写入": True, "已获取": False, "资源": record}

    def _download(self, request: dict[str, Any]) -> dict[str, Any]:
        source = self._source(request)
        if not source:
            return self._failure("来源或本地位置未知")
        access = self._access_result(request, source)
        if access is not None:
            return access
        if not _is_url(source):
            if Path(source).expanduser().exists():
                return {"状态": "已在本地", "已写入": False, "已获取": False, "位置": source}
            return self._failure("本地位置不存在", source=source)
        failure = self._probe_failure(request, source)
        if failure:
            return failure
        try:
            location = self._downloader(source)
        except HTTPError as exc:
            return self._http_failure(request, source, exc)
        except Exception as exc:  # the caller needs the real failure, not a success claim
            return self._failure(f"获取失败: {exc}", source=source)
        return {"状态": "已获取", "已写入": False, "已获取": True, "位置": location}

    def _access_result(self, request: dict[str, Any], source: str) -> dict[str, Any] | None:
        if request.get("需登录") or request.get("付费"):
            return {
                "状态": "需本人操作",
                "已写入": False,
                "已获取": False,
                "入口": source,
                "费用": request.get("费用") or UNKNOWN,
                "替代": request.get("替代") or UNKNOWN,
            }
        return None

    def _filter(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        fields = {key: value for key, value in query.items() if key in REQUIRED_FIELDS and value not in (None, "")}
        records = self.list()
        if not fields:
            return records
        return [record for record in records if all(record.get(key) == value for key, value in fields.items())]

    def _source(self, request: dict[str, Any]) -> str:
        value = request.get("来源或本地位置")
        return str(value).strip() if value else ""

    def _has_source(self, source: str) -> bool:
        wanted = _canonical_source(source)
        return any(_canonical_source(str(record.get("来源或本地位置", ""))) == wanted for record in self.list())

    def _http_failure(self, request, source, error):
        with error:
            if error.code in (401, 402):
                flag = "需登录" if error.code == 401 else "付费"
                return self._access_result({**request, flag: True}, source)
            return self._failure(f"来源地址不可达: HTTP {error.code}", source=source)

    def _probe_failure(self, request, source):
        try:
            if self._probe(source):
                return None
        except HTTPError as exc:
            return self._http_failure(request, source, exc)
        except Exception:
            pass
        return self._failure("来源地址不可达", source=source)

    @staticmethod
    def _probe_url(source: str) -> bool:
        request = urllib.request.Request(source, method="HEAD")
        with urllib.request.urlopen(request, timeout=5) as response:
            return 200 <= response.status < 400

    @staticmethod
    def _download_url(source: str) -> str:
        parsed = urllib.parse.urlsplit(source)
        name = Path(parsed.path).name or "resource.download"
        target = Path(tempfile.gettempdir()) / name
        with urllib.request.urlopen(source, timeout=15) as response:
            target.write_bytes(response.read())
        return str(target)

    @staticmethod
    def _is_placeholder(value: dict[str, Any]) -> bool:
        return all(value.get(field) in (None, "") for field in REQUIRED_FIELDS)

    @staticmethod
    def _failure(reason: str, *, source: str | None = None) -> dict[str, Any]:
        result: dict[str, Any] = {"状态": "失败", "已写入": False, "已获取": False, "原因": reason}
        if source:
            result["来源或本地位置"] = source
        return result
