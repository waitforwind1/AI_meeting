"""Meeting minutes generation: offline heuristics plus optional LLM refinement."""

from __future__ import annotations

import difflib
import json
import re
import urllib.error
import urllib.request
from datetime import date, datetime
from typing import Iterable, Sequence

from .config import Config, short_time
from .textutil import (
    CUE_ACTION,
    CUE_DECISION,
    CUE_HIGH,
    CUE_LOW,
    CUE_REQUIREMENT,
    CUE_RISK,
    NAME_COLON,
    SPEAK_VERB,
    STOPWORDS,
    extract_due,
    extract_owner,
    keywords,
    normalize_text,
    resolve_date,
    split_sentences,
    tokens,
)

SPEAKER_PREFIX = re.compile(
    r"^([\u4e00-\u9fff]{2,4})(?:说|表示|认为|提出|建议|补充|回答|强调|指出|介绍|说明|觉得|反馈|问)[，,:：]?\s*"
)

KIND_RULES: list[tuple[str, re.Pattern]] = [
    ("约束", re.compile(r"不能|不要|禁止|必须|务必|安全|权限|隐私|合规|性能|准确率|兼容|本地")),
    ("功能", re.compile(r"支持|新增|增加|实现|导出|导入|界面|页面|功能|接入|集成|搜索|统计|提醒")),
    ("优化", re.compile(r"优化|改进|提升|体验|速度|效率|简化|重构")),
]

# A sentence only counts as a requirement when it carries an explicit ask.
REQ_STRONG = re.compile(
    r"需求|要求|必须|务必|不能|不要|禁止|支持|新增|增加|实现|兼容|确保|保证|统一|规范|统一口径"
)
REQ_WEAK = re.compile(r"需要|优化|改进|界面|页面|体验|功能|流程|性能|安全|权限|准确率|导出|导入|接入|集成")
REQ_MODAL = re.compile(r"需要|要求|必须|务必|应该|一定要|不能|不要|禁止|支持|新增|增加|实现|优化|改进|确保|保证|建议")
PAST_REPORT = re.compile(r"已经|目前已|上次|之前已经|昨天|测下来|测试下来|大概|左右|基本|差不多|完成了|上线了|跑通了")

FILLER_PREFIX = re.compile(r"^(?:好的|好|嗯|呃|那个|就是|然后|另外|所以说|那么|行)[，,、\s]*")
MAX_ITEMS = 12


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


# --------------------------------------------------------------- sentence
def build_sentences(segments: Sequence[dict]) -> list[dict]:
    """Flatten ASR segments into clean sentence records with speaker hints."""
    sentences: list[dict] = []
    seen: list[str] = []
    for seg in segments:
        text = normalize_text(seg.get("text") or "")
        if not text:
            continue
        pieces = split_sentences(text)
        if not pieces:
            continue
        total = max(0.1, float(seg.get("end", 0)) - float(seg.get("start", 0)))
        offset = 0.0
        for piece in pieces:
            speaker = seg.get("speaker") or ""
            match = NAME_COLON.match(piece)
            if match and len(piece) > len(match.group(0)) + 4:
                speaker = match.group(1)
                piece = piece[match.end() :].strip()
            else:
                match = SPEAKER_PREFIX.match(piece)
                if match:
                    speaker = match.group(1)
                    piece = piece[match.end() :].strip()
            piece = piece.strip(" ，,、")
            if len(piece) < 2:
                offset += total / len(pieces)
                continue
            if _is_duplicate(piece, seen):
                offset += total / len(pieces)
                continue
            start = float(seg.get("start", 0)) + offset
            end = start + total / len(pieces)
            sentences.append(
                {
                    "text": piece,
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "speaker": speaker if len(speaker) >= 2 else "",
                }
            )
            seen = (seen + [piece])[-8:]
            offset += total / len(pieces)
    return sentences


def _is_duplicate(text: str, seen: Sequence[str]) -> bool:
    for old in seen:
        if old == text:
            return True
        if len(old) > 6 and len(text) > 6:
            ratio = difflib.SequenceMatcher(None, old, text).ratio()
            if ratio > 0.92:
                return True
    return False


def _clean(text: str) -> str:
    text = FILLER_PREFIX.sub("", text.strip())
    return text.strip(" ，,、。；")


def _score_sentences(sentences: Sequence[dict]) -> dict[int, float]:
    freq: dict[str, int] = {}
    for sentence in sentences:
        for token in set(tokens(sentence["text"])):
            freq[token] = freq.get(token, 0) + 1
    cue_bonus = re.compile(
        r"决定|结论|需求|目标|计划|上线|负责|风险|问题|方案|确认|总结|重点|截止|完成|必须|不能"
    )
    scores: dict[int, float] = {}
    total = max(1, len(sentences))
    for idx, sentence in enumerate(sentences):
        text = sentence["text"]
        words = tokens(text)
        if not words:
            continue
        weight = sum(freq.get(w, 0) for w in set(words)) / (len(words) ** 0.5)
        weight *= 1.0 + 0.15 * min(4, len(cue_bonus.findall(text)))
        if 10 <= len(text) <= 80:
            weight *= 1.15
        if len(text) < 8:
            weight *= 0.6
        if idx >= total * 0.75:
            weight *= 1.08
        if re.search(r"^(?:然后|那个|就是|嗯|呃)", text):
            weight *= 0.75
        scores[idx] = weight
    return scores


def _pick_summary(sentences: Sequence[dict], scores: dict[int, float], limit: int = 6) -> list[str]:
    ranked = sorted(scores, key=lambda i: scores[i], reverse=True)
    chosen: list[int] = []
    used_words: set[str] = set()
    for idx in ranked:
        if len(chosen) >= limit:
            break
        words = set(tokens(sentences[idx]["text"]))
        if words and len(words & used_words) / max(1, len(words)) > 0.7:
            continue
        chosen.append(idx)
        used_words |= words
    chosen.sort()
    return [sentences[i]["text"] if sentences[i]["text"][-1] in "。！？" else sentences[i]["text"] + "。" for i in chosen]


def _dedupe(items: Iterable[str], threshold: float = 0.82) -> list[str]:
    kept: list[str] = []
    for item in items:
        item = item.strip()
        if not item:
            continue
        if any(difflib.SequenceMatcher(None, item, old).ratio() > threshold for old in kept):
            continue
        kept.append(item)
    return kept


def _kind_of(text: str) -> str:
    for kind, pattern in KIND_RULES:
        if pattern.search(text):
            return kind
    return "需求"


def _priority_of(text: str) -> str:
    if CUE_HIGH.search(text):
        return "高"
    if CUE_LOW.search(text):
        return "低"
    return "中"


def _speaker_duration(sentences: Sequence[dict]) -> list[dict]:
    totals: dict[str, float] = {}
    for sentence in sentences:
        speaker = sentence.get("speaker") or ""
        if not speaker:
            continue
        totals[speaker] = totals.get(speaker, 0.0) + max(0.0, sentence["end"] - sentence["start"])
    total = sum(totals.values()) or 1.0
    return [
        {"name": name, "seconds": round(seconds, 1), "ratio": round(seconds / total, 3)}
        for name, seconds in sorted(totals.items(), key=lambda kv: -kv[1])
        if seconds > 1
    ]


# ------------------------------------------------------------------ topics
def _build_topics(sentences: Sequence[dict], scores: dict[int, float]) -> list[dict]:
    if not sentences:
        return []
    blocks: list[list[int]] = []
    current: list[int] = []
    for index, sentence in enumerate(sentences):
        gap = sentence["start"] - sentences[current[-1]]["start"] if current else 0
        if current and (gap > 90 or len(current) >= 14):
            blocks.append(current)
            current = []
        current.append(index)
    if current:
        blocks.append(current)

    topics: list[dict] = []
    for block in blocks:
        text = "。".join(sentences[i]["text"] for i in block)
        words = keywords(text, 4)
        title = "·".join(words[:2]) if words else "讨论"
        ranked = sorted(block, key=lambda i: scores.get(i, 0.0), reverse=True)
        points = [sentences[i]["text"] for i in ranked[:3] if len(sentences[i]["text"]) >= 10]
        if not points:
            points = [sentences[block[0]]["text"]]
        topics.append(
            {
                "title": title,
                "start": sentences[block[0]]["start"],
                "end": sentences[block[-1]]["end"],
                "points": points,
            }
        )
    return topics[:8]


def _is_requirement(text: str) -> bool:
    """Decide whether a sentence states a requirement/constraint rather than reporting."""
    if len(text) < 8 or text.endswith("？"):
        return False
    if not (REQ_STRONG.search(text) or REQ_WEAK.search(text)):
        return False
    if CUE_DECISION.search(text) and not REQ_MODAL.search(text) and not re.search(r"需求|要求", text):
        return False
    if PAST_REPORT.search(text) and not REQ_MODAL.search(text):
        return False
    if REQ_STRONG.search(text) or REQ_MODAL.search(text):
        return True
    return bool(REQ_WEAK.search(text) and re.search(r"需求|建议|希望|最好|优先级|必须|记得", text))


def _match_roster(name: str, roster: Sequence[str]) -> str:
    """Map an ASR-mangled name (李纳) onto the known roster (李娜) when unambiguous."""
    if not name or not roster:
        return name
    if name in roster:
        return name
    candidates = [
        r for r in roster if len(r) == len(name) and difflib.SequenceMatcher(None, name, r).ratio() >= 0.5
    ]
    return candidates[0] if len(candidates) == 1 else name


# ------------------------------------------------------------------ engine
def analyze(
    segments: Sequence[dict],
    meta: dict | None = None,
    roster: Sequence[str] = (),
) -> dict:
    """Rule-based minutes. Fast, offline and deterministic."""
    meta = meta or {}
    created = meta.get("created_at")
    try:
        base_date = datetime.fromisoformat(created).date() if created else date.today()
    except (TypeError, ValueError):
        base_date = date.today()

    sentences = build_sentences(segments)
    if not sentences:
        return _empty_minutes()

    roster = [r for r in roster if r]
    if roster:
        for sentence in sentences:
            if sentence.get("speaker"):
                sentence["speaker"] = _match_roster(sentence["speaker"], roster)

    all_text = "。".join(s["text"] for s in sentences)
    scores = _score_sentences(sentences)
    participants = _detect_participants(sentences, roster)

    decisions: list[dict] = []
    requirements: list[dict] = []
    actions: list[dict] = []
    risks: list[dict] = []
    questions: list[dict] = []

    for sentence in sentences:
        text = sentence["text"]
        stamp = short_time(sentence["start"])
        if CUE_DECISION.search(text) and len(text) >= 6 and not text.endswith("？"):
            decisions.append({"text": _clean(text), "time": stamp, "seconds": sentence["start"]})
        if _is_requirement(text):
            owner = extract_owner(text, participants)
            due, due_date = extract_due(text, base_date)
            requirements.append(
                {
                    "text": _clean(text),
                    "kind": _kind_of(text),
                    "owner": owner,
                    "due": due,
                    "due_date": due_date,
                    "priority": _priority_of(text),
                    "time": stamp,
                    "seconds": sentence["start"],
                }
            )
        if CUE_ACTION.search(text) and len(text) >= 6:
            owner = extract_owner(text, participants)
            due, due_date = extract_due(text, base_date)
            if owner or due or re.search(r"我(?:来|去|负责)|我们(?:来|负责)", text):
                if not owner and sentence["speaker"]:
                    owner = sentence["speaker"]
                if not owner and re.search(r"我(?:来|去|负责)", text) and participants:
                    owner = participants[0]
                actions.append(
                    {
                        "task": _clean(text),
                        "owner": owner,
                        "due": due,
                        "due_date": due_date,
                        "priority": _priority_of(text),
                        "done": False,
                        "time": stamp,
                        "seconds": sentence["start"],
                    }
                )
        if CUE_RISK.search(text) and len(text) >= 8:
            risks.append({"text": _clean(text), "time": stamp, "seconds": sentence["start"]})
        if text.endswith("？") or re.search(r"待确认|是否|有没有|怎么办|要不要", text):
            questions.append({"text": _clean(text), "time": stamp, "seconds": sentence["start"]})

    requirements = _pack(requirements, "R", "text")
    actions = _pack(actions, "A", "task")

    return {
        "summary": "".join(_pick_summary(sentences, scores)),
        "topics": _build_topics(sentences, scores),
        "decisions": _simple_list(decisions, "text"),
        "requirements": requirements,
        "actions": actions,
        "risks": _simple_list(risks, "text"),
        "questions": _simple_list(questions, "text"),
        "keywords": keywords(all_text, 12),
        "participants": participants,
        "speakers": _speaker_duration(sentences),
        "generated_by": "local",
        "updated_at": _now(),
    }


def _empty_minutes() -> dict:
    return {
        "summary": "",
        "topics": [],
        "decisions": [],
        "requirements": [],
        "actions": [],
        "risks": [],
        "questions": [],
        "keywords": [],
        "participants": [],
        "speakers": [],
        "generated_by": "local",
        "updated_at": _now(),
    }


def _detect_participants(sentences: Sequence[dict], roster: Sequence[str]) -> list[str]:
    names = [s["speaker"] for s in sentences if s.get("speaker")]
    if roster:
        names.extend(roster)
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    ordered = [n for n, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 1]
    return ordered[:8]


def _pack(items: list[dict], prefix: str, text_key: str) -> list[dict]:
    if not items:
        return []
    kept: list[dict] = []
    seen: list[str] = []
    for item in items:
        text = item[text_key]
        if any(difflib.SequenceMatcher(None, text, old).ratio() > 0.85 for old in seen):
            # keep the richer record (with owner / due filled in)
            continue
        seen.append(text)
        kept.append(item)
    kept = kept[:MAX_ITEMS]
    for index, item in enumerate(kept, start=1):
        item["id"] = f"{prefix}{index}"
    return kept


def _simple_list(items: list[dict], key: str) -> list[dict]:
    kept: list[dict] = []
    seen: list[str] = []
    for item in items:
        text = item[key]
        if any(difflib.SequenceMatcher(None, text, old).ratio() > 0.85 for old in seen):
            continue
        seen.append(text)
        kept.append(item)
    return kept[:MAX_ITEMS]


# ------------------------------------------------------------------- LLM
LLM_SYSTEM = """你是一位资深的中文会议秘书。你会收到一场会议的逐字稿（带时间戳，可能没有发言人标签），
请提炼结构化会议纪要。只依据逐字稿，不要编造。输出严格 JSON，不要使用 markdown 代码块。

JSON 结构：
{
  "summary": "150-300 字会议摘要，说明背景、讨论过程和结论",
  "topics": [{"title": "议题名", "points": ["要点1", "要点2"]}],
  "decisions": ["已确定的结论/决议，含必要背景"],
  "requirements": [{"text": "需求或约束的完整描述", "kind": "功能|约束|优化", "owner": "负责人，未知留空", "due": "截止时间原文，未知留空", "priority": "高|中|低"}],
  "actions": [{"task": "具体待办", "owner": "负责人，未知留空", "due": "截止时间原文，未知留空", "priority": "高|中|低"}],
  "risks": ["风险、阻塞或依赖"],
  "questions": ["尚未确认、需要后续澄清的问题"]
}

要求：决议和需求要具体、可执行；不要把寒暄写成纪要；owner 只能是逐字稿中出现的人名。"""


def llm_minutes(transcript_text: str, meta: dict, cfg: Config, timeout: int = 180) -> dict:
    base_url = str(cfg.get("llm_base_url", "")).strip().rstrip("/")
    api_key = str(cfg.get("llm_api_key", "")).strip()
    model = str(cfg.get("llm_model", "")).strip()
    if not base_url or not model:
        raise RuntimeError("请先在设置中配置大模型接口地址与模型名")
    if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
        raise RuntimeError("请先在设置中填写 API Key")

    prompt = (
        f"会议标题：{meta.get('title', '')}\n"
        f"会议时间：{meta.get('created_at', '')}\n"
        f"时长：{short_time(meta.get('duration') or 0)}\n"
        f"逐字稿：\n{transcript_text[:60000]}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": LLM_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "stream": False,
    }
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "AI-Meeting/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"接口返回 {exc.code}：{detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接大模型接口：{exc.reason}") from exc

    content = ""
    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"接口返回格式异常：{str(body)[:300]}") from exc
    data = _parse_json(content)
    return normalize_minutes(data, source="llm")


def ping_llm(base_url: str, api_key: str, model: str, timeout: int = 30) -> str:
    """Send a tiny request to verify the endpoint/key configuration."""
    base_url = (base_url or "").strip().rstrip("/")
    if not base_url or not model:
        raise RuntimeError("请填写接口地址与模型名")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "回复两个字：可用"}],
        "temperature": 0,
        "max_tokens": 16,
        "stream": False,
    }
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "AI-Meeting/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        return str(body["choices"][0]["message"]["content"]).strip()[:40]
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"接口返回 {exc.code}：{detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接：{exc.reason}") from exc
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("接口返回格式异常") from exc


def _parse_json(content: str) -> dict:
    content = (content or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    try:
        return json.loads(content)
    except ValueError:
        pass
    start, end = content.find("{"), content.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except ValueError:
            pass
    raise RuntimeError("大模型没有返回合法 JSON，请重试或换一个模型")


def normalize_minutes(data: dict, source: str = "llm") -> dict:
    """Coerce an LLM answer into the internal schema."""
    def as_list(value) -> list:
        if isinstance(value, list):
            return value
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return []

    out = _empty_minutes()
    out["summary"] = str(data.get("summary") or "").strip()
    topics = []
    for topic in as_list(data.get("topics"))[:8]:
        if isinstance(topic, dict):
            points = [str(p).strip() for p in as_list(topic.get("points")) if str(p).strip()]
            topics.append(
                {
                    "title": str(topic.get("title") or "议题").strip(),
                    "points": points[:5],
                    "start": float(topic.get("start") or 0),
                    "end": float(topic.get("end") or 0),
                }
            )
        elif isinstance(topic, str):
            topics.append({"title": topic.strip(), "points": [], "start": 0, "end": 0})
    out["topics"] = topics

    out["decisions"] = [{"text": str(d).strip(), "time": "", "seconds": 0} for d in as_list(data.get("decisions")) if str(d).strip()][:MAX_ITEMS]
    for prefix, key, field in (("R", "requirements", "text"), ("A", "actions", "task")):
        items = []
        for raw in as_list(data.get(key))[:MAX_ITEMS]:
            if isinstance(raw, str):
                raw = {field: raw}
            if not isinstance(raw, dict):
                continue
            text = str(raw.get(field) or "").strip()
            if not text:
                continue
            priority = str(raw.get("priority") or "中").strip()
            if priority not in ("高", "中", "低"):
                priority = "中"
            item = {
                field: text,
                "owner": str(raw.get("owner") or "").strip(),
                "due": str(raw.get("due") or "").strip(),
                "priority": priority,
                "time": "",
                "seconds": 0,
            }
            if key == "requirements":
                item["kind"] = str(raw.get("kind") or "需求").strip() or "需求"
                item["due_date"] = resolve_date(item["due"]) if item["due"] else ""
            else:
                item["due_date"] = resolve_date(item["due"]) if item["due"] else ""
                item["done"] = False
            items.append(item)
        for index, item in enumerate(items, start=1):
            item["id"] = f"{prefix}{index}"
        out[key] = items

    out["risks"] = [{"text": str(r).strip(), "time": "", "seconds": 0} for r in as_list(data.get("risks")) if str(r).strip()][:MAX_ITEMS]
    out["questions"] = [{"text": str(q).strip(), "time": "", "seconds": 0} for q in as_list(data.get("questions")) if str(q).strip()][:MAX_ITEMS]
    out["keywords"] = [str(k).strip() for k in as_list(data.get("keywords")) if str(k).strip()][:12]
    out["participants"] = []
    out["speakers"] = []
    out["generated_by"] = source
    out["updated_at"] = _now()
    return out


def merge_minutes(local: dict, refined: dict) -> dict:
    """LLM output wins, but keep timestamps, speakers and ids from the local pass."""
    out = dict(local)
    for key in ("summary", "topics", "decisions", "requirements", "actions", "risks", "questions", "keywords"):
        value = refined.get(key)
        if value:
            out[key] = value
    out["generated_by"] = refined.get("generated_by", "llm")
    out["updated_at"] = refined.get("updated_at", _now())
    return out


# ---------------------------------------------------------------- exports
def wrap_text(text: str, width: int = 46) -> list[str]:
    """Simple CJK-aware line wrapper for plain-text export."""
    if not text:
        return [""]
    lines: list[str] = []
    current = ""
    for char in text:
        current += char
        width_units = sum(2 if ord(c) > 127 else 1 for c in current)
        if width_units >= width * 2:
            lines.append(current)
            current = ""
    if current:
        lines.append(current)
    return lines


def to_markdown(minutes: dict, meta: dict, include_transcript: bool = True, segments: Sequence[dict] | None = None) -> str:
    title = meta.get("title") or "会议纪要"
    created = str(meta.get("created_at") or "").replace("T", " ")[:16]
    duration = short_time(meta.get("duration") or 0)
    participants = "、".join(minutes.get("participants") or []) or "未识别"
    lines = [f"# {title}", ""]
    lines.append(f"> 时间：{created}　|　时长：{duration}　|　参与人：{participants}")
    if meta.get("model"):
        lines.append(f"> 转写模型：{meta.get('model')}　|　纪要生成：{'大模型精炼' if minutes.get('generated_by') == 'llm' else '本地规则'}")
    lines.append("")

    if minutes.get("summary"):
        lines += ["## 会议摘要", "", minutes["summary"].strip(), ""]

    topics = minutes.get("topics") or []
    if topics:
        lines += ["## 议题与讨论", ""]
        for index, topic in enumerate(topics, start=1):
            span = ""
            if topic.get("end"):
                span = f"（{short_time(topic.get('start', 0))}–{short_time(topic['end'])}）"
            lines.append(f"### {index}. {topic.get('title', '议题')}{span}")
            for point in topic.get("points", []):
                lines.append(f"- {point}")
            lines.append("")

    decisions = minutes.get("decisions") or []
    if decisions:
        lines += ["## 会议决议", ""]
        for item in decisions:
            stamp = f"[{item['time']}] " if item.get("time") else ""
            lines.append(f"- {stamp}{item.get('text', '')}")
        lines.append("")

    requirements = minutes.get("requirements") or []
    if requirements:
        lines += ["## 需求与约束", "", "| 编号 | 需求 | 类型 | 负责人 | 截止 | 优先级 |", "| --- | --- | --- | --- | --- | --- |"]
        for item in requirements:
            lines.append(
                "| {id} | {text} | {kind} | {owner} | {due} | {priority} |".format(
                    id=item.get("id", ""),
                    text=str(item.get("text", "")).replace("|", "／"),
                    kind=item.get("kind", "需求"),
                    owner=item.get("owner") or "待定",
                    due=item.get("due") or "未定",
                    priority=item.get("priority", "中"),
                )
            )
        lines.append("")

    actions = minutes.get("actions") or []
    if actions:
        lines += ["## 待办事项", ""]
        for item in actions:
            mark = "x" if item.get("done") else " "
            owner = item.get("owner") or "待定"
            due = item.get("due") or "未定"
            lines.append(f"- [{mark}] {item.get('task', '')}（{owner} / {due} / 优先级 {item.get('priority', '中')}）")
        lines.append("")

    risks = minutes.get("risks") or []
    questions = minutes.get("questions") or []
    if risks or questions:
        lines += ["## 风险与待确认", ""]
        for item in risks:
            lines.append(f"- 风险：{item.get('text', '')}")
        for item in questions:
            lines.append(f"- 待确认：{item.get('text', '')}")
        lines.append("")

    if minutes.get("keywords"):
        lines += ["## 关键词", "", "、".join(minutes["keywords"]), ""]

    if include_transcript and segments:
        lines += ["## 逐字稿", ""]
        for seg in segments:
            stamp = short_time(seg.get("start", 0))
            speaker = seg.get("speaker") or ""
            prefix = f"**{speaker}**：" if speaker else ""
            lines.append(f"`[{stamp}]` {prefix}{seg.get('text', '')}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def to_plain_text(minutes: dict, meta: dict, segments: Sequence[dict] | None = None) -> str:
    title = meta.get("title") or "会议纪要"
    created = str(meta.get("created_at") or "").replace("T", " ")[:16]
    duration = short_time(meta.get("duration") or 0)
    participants = "、".join(minutes.get("participants") or []) or "未识别"
    lines = [title, "=" * 40, f"时间：{created}", f"时长：{duration}", f"参与人：{participants}", ""]
    if minutes.get("summary"):
        lines += ["【会议摘要】"] + wrap_text(minutes["summary"]) + [""]
    if minutes.get("topics"):
        lines.append("【议题与讨论】")
        for index, topic in enumerate(minutes["topics"], start=1):
            lines.append(f"{index}. {topic.get('title', '议题')}")
            for point in topic.get("points", []):
                lines.append("   - " + point)
        lines.append("")
    if minutes.get("decisions"):
        lines.append("【会议决议】")
        lines += ["- " + d.get("text", "") for d in minutes["decisions"]]
        lines.append("")
    if minutes.get("requirements"):
        lines.append("【需求与约束】")
        for item in minutes["requirements"]:
            lines.append(
                f"- {item.get('id', '')} {item.get('text', '')}（{item.get('kind', '')} / "
                f"{item.get('owner') or '待定'} / {item.get('due') or '未定'} / {item.get('priority', '中')}）"
            )
        lines.append("")
    if minutes.get("actions"):
        lines.append("【待办事项】")
        for item in minutes["actions"]:
            mark = "[x]" if item.get("done") else "[ ]"
            lines.append(f"{mark} {item.get('task', '')}（{item.get('owner') or '待定'} / {item.get('due') or '未定'}）")
        lines.append("")
    if minutes.get("risks") or minutes.get("questions"):
        lines.append("【风险与待确认】")
        lines += ["- 风险：" + item.get("text", "") for item in minutes.get("risks") or []]
        lines += ["- 待确认：" + item.get("text", "") for item in minutes.get("questions") or []]
        lines.append("")
    if segments:
        lines.append("【逐字稿】")
        for seg in segments:
            speaker = f"{seg.get('speaker')}：" if seg.get("speaker") else ""
            lines.append(f"[{short_time(seg.get('start', 0))}] {speaker}{seg.get('text', '')}")
        lines.append("")
    return "\n".join(lines)


def transcript_plain_text(segments: Sequence[dict], with_time: bool = True) -> str:
    out: list[str] = []
    for seg in segments:
        if with_time:
            speaker = f"{seg.get('speaker')}：" if seg.get("speaker") else ""
            out.append(f"[{short_time(seg.get('start', 0))}] {speaker}{seg.get('text', '')}")
        else:
            out.append(str(seg.get("text", "")))
    return "\n".join(out)


def transcript_for_llm(segments: Sequence[dict], per_line: bool = True) -> str:
    if not per_line:
        return "".join(s.get("text", "") for s in segments)
    return "\n".join(
        f"[{short_time(seg.get('start', 0))}] {seg.get('text', '')}" for seg in segments
    )


def summary_line(minutes: dict, limit: int = 60) -> str:
    text = (minutes.get("summary") or "").strip()
    text = re.sub(r"\s+", "", text)
    return text[:limit] + ("…" if len(text) > limit else "")


def stopword_ratio(text: str) -> float:
    words = tokens(text)
    if not words:
        return 1.0
    return sum(1 for w in words if w in STOPWORDS) / len(words)