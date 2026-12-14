"""Meeting storage: metadata, transcripts, minutes, exports and recovery."""

from __future__ import annotations

import html
import json
import logging
import random
import shutil
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .audio import mix_to_16k, repair_wav
from .config import Config, short_time
from .minutes import to_markdown, to_plain_text

log = logging.getLogger(__name__)

STATUS_LABELS = {
    "recording": "录音中",
    "transcribing": "转写中",
    "analyzing": "生成纪要中",
    "ready": "已完成",
    "failed": "失败",
    "interrupted": "已中断",
}


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Store:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    # ------------------------------------------------------------------ paths
    @property
    def meetings_dir(self) -> Path:
        path = self.cfg.meetings_dir / "meetings"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def trash_dir(self) -> Path:
        path = self.cfg.data_dir / "trash"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def dir(self, meeting_id: str) -> Path:
        return self.meetings_dir / meeting_id

    def meta_path(self, meeting_id: str) -> Path:
        return self.dir(meeting_id) / "meta.json"

    # ------------------------------------------------------------------- CRUD
    def new(self, title: str = "", source: str = "mic", model: str = "") -> dict:
        now = datetime.now()
        meeting_id = f"{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(0, 0xFFFF):04x}"
        path = self.dir(meeting_id)
        path.mkdir(parents=True, exist_ok=True)
        meta = {
            "id": meeting_id,
            "title": title.strip() or f"{now.strftime('%m月%d日 %H:%M')} 的会议",
            "created_at": now.replace(microsecond=0).isoformat(),
            "ended_at": "",
            "duration": 0.0,
            "status": "recording",
            "source": source,
            "model": model or str(self.cfg.get("model_size", "small")),
            "language": str(self.cfg.get("language", "zh")),
            "participants": [],
            "audio": "",
            "has_system_audio": False,
            "error": "",
            "summary": "",
            "action_count": 0,
            "requirement_count": 0,
            "decision_count": 0,
            "keywords": [],
        }
        write_json(self.meta_path(meeting_id), meta)
        return meta

    def get(self, meeting_id: str) -> dict | None:
        return read_json(self.meta_path(meeting_id))

    def update(self, meeting_id: str, **fields) -> dict | None:
        meta = self.get(meeting_id)
        if meta is None:
            return None
        meta.update(fields)
        write_json(self.meta_path(meeting_id), meta)
        return meta

    def save_transcript(self, meeting_id: str, transcript: dict) -> None:
        write_json(self.dir(meeting_id) / "transcript.json", transcript)

    def load_transcript(self, meeting_id: str) -> dict:
        data = read_json(self.dir(meeting_id) / "transcript.json")
        return data or {"segments": [], "language": "", "duration": 0, "model": "", "text": ""}

    def save_minutes(self, meeting_id: str, minutes: dict) -> None:
        write_json(self.dir(meeting_id) / "minutes.json", minutes)
        meta = self.get(meeting_id) or {}
        write_json(
            self.meta_path(meeting_id),
            {
                **meta,
                "summary": (minutes.get("summary") or "")[:400],
                "action_count": len(minutes.get("actions") or []),
                "requirement_count": len(minutes.get("requirements") or []),
                "decision_count": len(minutes.get("decisions") or []),
                "keywords": (minutes.get("keywords") or [])[:12],
                "participants": minutes.get("participants") or meta.get("participants") or [],
            },
        )

    def load_minutes(self, meeting_id: str) -> dict:
        return read_json(self.dir(meeting_id) / "minutes.json") or {}

    def load(self, meeting_id: str) -> dict:
        return {
            "meta": self.get(meeting_id) or {},
            "transcript": self.load_transcript(meeting_id),
            "minutes": self.load_minutes(meeting_id),
        }

    def delete(self, meeting_id: str, to_trash: bool = True) -> None:
        path = self.dir(meeting_id)
        if not path.exists():
            return
        if to_trash:
            target = self.trash_dir / f"{meeting_id}-{datetime.now().strftime('%H%M%S')}"
            try:
                shutil.move(str(path), str(target))
                return
            except OSError:
                pass
        shutil.rmtree(path, ignore_errors=True)

    # ------------------------------------------------------------------ query
    def list(self, query: str = "", status: str | None = None) -> list[dict]:
        items: list[dict] = []
        query = (query or "").strip().lower()
        for meta_path in self.meetings_dir.glob("*/meta.json"):
            meta = read_json(meta_path)
            if not isinstance(meta, dict) or not meta.get("id"):
                continue
            if status and meta.get("status") != status:
                continue
            if query and not self._matches(meta, query):
                continue
            items.append(meta)
        items.sort(key=lambda m: m.get("created_at") or "", reverse=True)
        return items

    def _matches(self, meta: dict, query: str) -> bool:
        haystack = " ".join(
            str(meta.get(key) or "")
            for key in ("title", "summary", "participants", "keywords", "created_at")
        ).lower()
        if query in haystack:
            return True
        transcript = self.load_transcript(meta["id"])
        text = (transcript.get("text") or "").lower()
        if query in text:
            return True
        return any(query in str(seg.get("text", "")).lower() for seg in transcript.get("segments", []))

    def stats(self) -> dict:
        items = self.list()
        total = sum(float(m.get("duration") or 0) for m in items)
        disk = 0
        for meta in items:
            path = self.dir(meta["id"])
            if path.exists():
                disk += sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
        return {"count": len(items), "seconds": total, "bytes": disk}

    # ---------------------------------------------------------------- files
    def audio_path(self, meeting_id: str) -> Path:
        return self.dir(meeting_id) / "audio.wav"

    def mark_ready(self, meeting_id: str, duration: float | None = None) -> dict | None:
        fields = {"status": "ready", "ended_at": datetime.now().replace(microsecond=0).isoformat(), "error": ""}
        if duration is not None:
            fields["duration"] = round(duration, 1)
        fields["audio"] = "audio.wav"
        return self.update(meeting_id, **fields)

    def recover(self) -> list[str]:
        """Repair meetings left behind by a crash / power loss."""
        recovered: list[str] = []
        for meta_path in self.meetings_dir.glob("*/meta.json"):
            meta = read_json(meta_path)
            if not isinstance(meta, dict):
                continue
            if meta.get("status") not in ("recording", "transcribing", "analyzing"):
                continue
            meeting_id = meta["id"]
            folder = self.dir(meeting_id)
            mic = folder / "source_mic.wav"
            sys_wav = folder / "source_sys.wav"
            for path in (mic, sys_wav):
                if path.exists():
                    repair_wav(path)
            audio = folder / "audio.wav"
            if not audio.exists():
                try:
                    if mic.exists() or sys_wav.exists():
                        mix_to_16k(
                            mic if mic.exists() else None,
                            sys_wav if sys_wav.exists() else None,
                            audio,
                        )
                except Exception as exc:  # noqa: BLE001
                    log.warning("recover mix failed for %s: %s", meeting_id, exc)
            if audio.exists():
                self.update(meeting_id, status="interrupted", audio="audio.wav", error="上次意外退出，已恢复录音，可重新转写。")
            else:
                self.update(meeting_id, status="failed", error="录音数据丢失")
            recovered.append(meeting_id)
        return recovered

    # --------------------------------------------------------------- exports
    def export(self, meeting_id: str, fmt: str, dest: Path, include_transcript: bool = True) -> Path:
        data = self.load(meeting_id)
        meta, minutes = data["meta"], data["minutes"]
        segments = data["transcript"].get("segments") or []
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "md":
            text = to_markdown(minutes, meta, include_transcript=include_transcript, segments=segments)
        elif fmt == "txt":
            text = to_plain_text(minutes, meta, segments if include_transcript else None)
        elif fmt == "html":
            text = to_html(minutes, meta, segments if include_transcript else [])
        else:
            raise ValueError(f"unsupported export format: {fmt}")
        dest.write_text(text, encoding="utf-8")
        return dest

    def suggested_name(self, meeting_id: str, suffix: str) -> str:
        meta = self.get(meeting_id) or {}
        safe = "".join(ch for ch in str(meta.get("title") or meeting_id) if ch not in '\\/:*?"<>|')[:60]
        stamp = str(meta.get("created_at") or "")[:10].replace("-", "")
        return f"{stamp}-{safe}.{suffix}" if safe else f"{meeting_id}.{suffix}"


def _e(value) -> str:
    return html.escape(str(value or ""))


def to_html(minutes: dict, meta: dict, segments: Iterable[dict]) -> str:
    title = _e(meta.get("title") or "会议纪要")
    created = _e(str(meta.get("created_at") or "").replace("T", " ")[:16])
    duration = short_time(meta.get("duration") or 0)
    participants = _e("、".join(minutes.get("participants") or []) or "未识别")

    parts: list[str] = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        f"<title>{title}</title><style>",
        ":root{color-scheme:light}",
        "body{font-family:'Microsoft YaHei','PingFang SC',system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 24px;color:#1f2430;line-height:1.75;background:#fff}",
        "h1{font-size:26px;margin-bottom:6px}h2{font-size:19px;margin-top:32px;border-left:4px solid #e8b400;padding-left:10px}",
        ".meta{color:#6b7484;font-size:13px;margin-bottom:24px}",
        ".summary{background:#fbf7e6;border:1px solid #f0e2a8;border-radius:10px;padding:14px 18px}",
        "table{border-collapse:collapse;width:100%;font-size:14px;margin-top:8px}th,td{border:1px solid #e3e6ec;padding:8px 10px;text-align:left}th{background:#f7f8fa}",
        ".stamp{color:#8a94a6;font-family:Consolas,monospace;font-size:12px;margin-right:8px}",
        ".transcript p{margin:6px 0;font-size:14px}",
        "</style></head><body>",
        f"<h1>{title}</h1>",
        f"<div class='meta'>时间：{created}　|　时长：{duration}　|　参与人：{participants}</div>",
    ]
    if minutes.get("summary"):
        parts.append(f"<div class='summary'>{_e(minutes['summary']).replace(chr(10), '<br>')}</div>")

    if minutes.get("topics"):
        parts.append("<h2>议题与讨论</h2>")
        for index, topic in enumerate(minutes["topics"], start=1):
            parts.append(f"<h3>{index}. {_e(topic.get('title'))}</h3><ul>")
            parts += [f"<li>{_e(p)}</li>" for p in topic.get("points", [])]
            parts.append("</ul>")

    if minutes.get("decisions"):
        parts.append("<h2>会议决议</h2><ul>")
        for item in minutes["decisions"]:
            stamp = f"<span class='stamp'>[{_e(item.get('time'))}]</span>" if item.get("time") else ""
            parts.append(f"<li>{stamp}{_e(item.get('text'))}</li>")
        parts.append("</ul>")

    if minutes.get("requirements"):
        parts.append("<h2>需求与约束</h2>")
        parts.append("<table><tr><th>编号</th><th>需求</th><th>类型</th><th>负责人</th><th>截止</th><th>优先级</th></tr>")
        for item in minutes["requirements"]:
            parts.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    _e(item.get("id")),
                    _e(item.get("text")),
                    _e(item.get("kind")),
                    _e(item.get("owner") or "待定"),
                    _e(item.get("due") or "未定"),
                    _e(item.get("priority")),
                )
            )
        parts.append("</table>")

    if minutes.get("actions"):
        parts.append("<h2>待办事项</h2><table><tr><th>完成</th><th>事项</th><th>负责人</th><th>截止</th></tr>")
        for item in minutes["actions"]:
            parts.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    "☑" if item.get("done") else "☐",
                    _e(item.get("task")),
                    _e(item.get("owner") or "待定"),
                    _e(item.get("due") or "未定"),
                )
            )
        parts.append("</table>")

    if minutes.get("risks") or minutes.get("questions"):
        parts.append("<h2>风险与待确认</h2><ul>")
        parts += [f"<li>风险：{_e(item.get('text'))}</li>" for item in minutes.get("risks") or []]
        parts += [f"<li>待确认：{_e(item.get('text'))}</li>" for item in minutes.get("questions") or []]
        parts.append("</ul>")

    segments = list(segments)
    if segments:
        parts.append("<h2>逐字稿</h2><div class='transcript'>")
        for seg in segments:
            speaker = f"<b>{_e(seg.get('speaker'))}</b>：" if seg.get("speaker") else ""
            parts.append(
                f"<p><span class='stamp'>[{short_time(seg.get('start', 0))}]</span>{speaker}{_e(seg.get('text'))}</p>"
            )
        parts.append("</div>")

    parts.append("</body></html>")
    return "\n".join(parts)