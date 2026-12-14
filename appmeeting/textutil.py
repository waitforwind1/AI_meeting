"""Chinese text helpers: cleanup, sentence splitting, keywords, entity hints."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Iterable, Sequence

try:  # optional dependency, gracefully degrades
    import jieba

    jieba.setLogLevel(60)
    _HAS_JIEBA = True
except Exception:  # pragma: no cover
    _HAS_JIEBA = False

try:  # optional dependency
    from opencc import OpenCC

    _T2S = OpenCC("t2s")
except Exception:  # pragma: no cover
    _T2S = None

CJK = r"\u4e00-\u9fff"

# Minimal fallback table so traditional text still gets normalised when opencc
# is not installed.
_T2S_FALLBACK = {
    "會": "会", "議": "议", "說": "说", "們": "们", "這": "这", "個": "个", "開": "开",
    "錄": "录", "轉": "转", "寫": "写", "線": "线", "離": "离", "準": "准", "確": "确",
    "導": "导", "數": "数", "據": "据", "雲": "云", "端": "端", "將": "将", "應": "应",
    "該": "该", "後": "后", "週": "周", "業": "业", "頁": "页", "辦": "办", "員": "员",
    "責": "责", "聯": "联", "繫": "系", "為": "为", "與": "与", "於": "于", "來": "来",
    "時": "时", "間": "间", "題": "题", "問": "问", "決": "决", "測": "测", "試": "试",
    "進": "进", "過": "过", "還": "还", "沒": "没", "無": "无", "點": "点", "總": "总",
    "結": "结", "經": "经", "驗": "验", "現": "现", "階": "阶", "構": "构", "簡": "简",
    "單": "单", "視": "视", "覺": "觉", "聽": "听", "記": "记", "憶": "忆", "讓": "让",
    "請": "请", "誰": "谁", "麼": "么", "機": "机", "軟": "软", "體": "体", "網": "网",
    "絡": "络", "電": "电", "腦": "脑", "終": "终", "戶": "户", "價": "价", "錢": "钱",
    "費": "费", "買": "买", "賣": "卖", "場": "场", "區": "区", "國": "国", "際": "际",
    "級": "级", "類": "类", "樣": "样", "種": "种", "麼": "么", "產": "产", "務": "务",
}

_FILLER = re.compile(r"[嗯呃啊哈哦唉]*(?:那|就是|然后就是|这个就是)[，,]?")
_SPACE_BETWEEN_CJK = re.compile(rf"([{CJK}])[ \t]+([{CJK}])")
_SPACE_BEFORE_PUNCT = re.compile(rf"[ \t]+([，。！？、；：）】」])")
_SPACE_AFTER_OPEN = re.compile(rf"([（【「])[ \t]+")
_SPACE_AFTER_PUNCT = re.compile(r"([，。！？、；：）】」])[ \t]+")
_MULTI_PUNCT = re.compile(r"([。！？，；：]){3,}")
_MULTI_SPACE = re.compile(r"\s+")

STOPWORDS = set(
    """
的 了 是 在 有 和 与 也 就 都 而 及 或 你 我 他 她 它 我们 你们 他们 她们 大家 咱们
这 那 这个 那个 这些 那些 这样 那样 这么 那么 什么 怎么 为什么 哪 哪些 谁 多少
一 一个 一些 一下 一点 一样 一直 一起 一定 一般 一边 已经 以后 以前 以及 以便
不 不是 不会 不能 不要 不过 不同 不错 没 没有 还没 可能 也许 大概 应该
可以 能够 会 要 想 让 把 被 给 跟 对 对于 关于 由于 因为 所以 但是 可是 然而 如果
虽然 即使 只要 只有 而且 并且 然后 接着 于是 因此 从而 另外 此外 同时 最后
首先 其次 再次 现在 目前 今天 明天 昨天 今年 去年 开始 结束 继续 时间 时候
情况 方面 结果 方式 方法 地方 东西 事情 时候 内容 部分 整体 全部 所有 主要 重要?
进行 出来 进来 上去 下来 起来 上说 来说 的话 而言 来说 来说 这边 那边 上面 下面
前面 后面 里面 外面 之内 之外 之间 之中 左右 上下 前后 以来 之后 之前 之类 等等
说 表示 认为 提出 建议 补充 回答 问 汇报 强调 指出 介绍 说明 觉得 说到 讲到 提到
嗯 呃 啊 哈 哦 唉 好的 行 是 对的 是的 对吧 对不对 好不好 行不行 是不是 有没有
公司 团队 项目 产品 客户 用户 系统 接口 功能 需求 方案 测试 上线 会议 会上 会后
""".split()
)

_CUE_DECISION = re.compile(
    r"决定|确定|敲定|定了|定下来|就这么|结论|最终|通过|同意|批准|达成一致|拍板|认可|采用|就这样"
)
_CUE_REQUIREMENT = re.compile(
    r"需求|要求|需要|必须|务必|一定|不能|不要|禁止|支持|新增|增加|优化|改进|实现|兼容|"
    r"上线|集成|接入|导出|导入|权限|安全|性能|准确率|规范|标准|流程|界面|体验|功能"
)
_CUE_ACTION = re.compile(
    r"负责|跟进|落实|推进|完成|提交|输出|整理|对接|排期|安排|确认|评估|处理|解决|反馈|"
    r"补齐|修复|验证|调研|撰写|拉通|拉个会|组织|输出"
)
_CUE_RISK = re.compile(r"风险|难点|阻塞|卡住|担心|隐患|来不及|延期|不确定|待确认|疑问|瓶颈|问题")
_CUE_HIGH = re.compile(r"必须|务必|紧急|优先|重点|关键|尽快|马上|立刻|一定要|最高")
_CUE_LOW = re.compile(r"可选|以后|后续|将来|有空|暂不|非必须|可以考虑|有时间")

SPEAK_VERB = re.compile(
    rf"([{CJK}]{{2,3}})(?:说|表示|认为|提出|建议|补充|回答|汇报|强调|指出|介绍|说明|觉得|反馈|问|同意|确认)"
)
NAME_COLON = re.compile(rf"^([{CJK}]{{2,3}})[：:]\s*")
SELF_INTRO = re.compile(rf"(?:我(?:是|叫)|这边是|我是来自[^，,]{{0,6}}的)\s*([{CJK}]{{2,3}})")

NAME_BLOCKLIST = {
    "我们", "你们", "他们", "她们", "大家", "咱们", "今天", "明天", "现在", "目前", "首先",
    "其次", "然后", "另外", "最后", "所以", "但是", "如果", "因为", "可以", "应该", "需要",
    "这个", "那个", "这样", "那样", "公司", "团队", "项目", "产品", "客户", "用户", "系统",
    "接口", "功能", "需求", "方案", "测试", "上线", "会议", "这边", "那边", "我们这边",
    "整体", "部分", "所有", "全部", "时间", "问题", "内容", "情况", "方面", "结果", "方式",
    "方法", "地方", "东西", "事情", "会上", "会后", "内部", "外部", "上面", "下面", "前面",
    "后面", "里面", "外面", "之间", "之前", "之后", "以上", "以下", "一是", "二是", "三是",
    "就是", "不是", "不能", "不会", "没有", "不错", "不行", "不好", "对的", "是的", "好的",
    "行吧", "好吧", "那那", "你这", "我这", "他也", "她也", "我就", "你就", "他就",
}

_WEEK_CN = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


# ---------------------------------------------------------------- normalise
def to_simplified(text: str) -> str:
    if not text:
        return text
    if _T2S is not None:
        try:
            return _T2S.convert(text)
        except Exception:
            pass
    return "".join(_T2S_FALLBACK.get(ch, ch) for ch in text)


def apply_glossary(text: str, spec: str | None) -> str:
    """Apply user-defined ASR fixes, e.g. "代办=待办,介面=界面"."""
    if not text or not spec:
        return text
    for pair in re.split(r"[，,;；\n]+", spec):
        pair = pair.strip()
        if not pair or "=" not in pair:
            continue
        wrong, right = (part.strip() for part in pair.split("=", 1))
        if wrong and right and wrong != right:
            text = text.replace(wrong, right)
    return text


def normalize_text(text: str, simplify: bool = True) -> str:
    """Clean up ASR output: simplified Chinese, tidy punctuation and spacing."""
    if not text:
        return ""
    if simplify:
        text = to_simplified(text)
    text = text.replace("\u3000", " ")
    text = text.replace(",", "，").replace(";", "；").replace(":", "：").replace("?", "？").replace("!", "！")
    text = _SPACE_BETWEEN_CJK.sub(r"\1\2", text)
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN.sub(r"\1", text)
    text = _MULTI_PUNCT.sub(lambda m: m.group(1), text)
    text = _MULTI_SPACE.sub(" ", text)
    return text.strip()


# ------------------------------------------------------------------ split
_SENT_END = re.compile(r"[。！？!?；;\n]+")
_SOFT_BREAK = re.compile(r"[，,、]")


def split_sentences(text: str, min_len: int = 6, max_len: int = 160) -> list[str]:
    """Split a paragraph into sentence-ish units, merging tiny fragments."""
    text = normalize_text(text)
    if not text:
        return []
    raw = [s.strip() for s in _SENT_END.split(text) if s.strip()]
    sentences: list[str] = []
    for chunk in raw:
        if len(chunk) <= max_len:
            sentences.append(chunk)
            continue
        pieces = _SOFT_BREAK.split(chunk)
        buf = ""
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            if len(buf) + len(piece) <= max_len * 0.7:
                buf = f"{buf}，{piece}" if buf else piece
            else:
                if buf:
                    sentences.append(buf)
                buf = piece
        if buf:
            sentences.append(buf)
    merged: list[str] = []
    pending = ""
    for sentence in sentences:
        if pending:
            sentence = f"{pending}，{sentence}"
            pending = ""
        if len(sentence) < min_len:
            if merged:
                merged[-1] = merged[-1] + "，" + sentence
            else:
                pending = sentence
            continue
        merged.append(sentence)
    if pending:
        if merged:
            merged[-1] = merged[-1] + "，" + pending
        else:
            merged.append(pending)
    return merged


# --------------------------------------------------------------- keywords
def tokens(text: str) -> list[str]:
    if not _HAS_JIEBA:
        return re.findall(rf"[{CJK}]{{2,4}}", text)
    return [t for t in jieba.lcut(text) if t.strip() and t not in STOPWORDS]


def keywords(texts: Iterable[str] | str, topk: int = 12) -> list[str]:
    raw = texts if isinstance(texts, str) else "\n".join(texts)
    raw = raw.strip()
    if not raw:
        return []
    if _HAS_JIEBA:
        try:
            from jieba import analyse

            found = analyse.extract_tags(raw, topK=topk * 2)
        except Exception:
            found = []
    else:
        found = []
    if not found:
        found = tokens(raw)
    out: list[str] = []
    for word in found:
        word = word.strip()
        if not word or word in STOPWORDS or len(word) < 2:
            continue
        if re.fullmatch(r"[\d\.\-%]+", word):
            continue
        if word not in out:
            out.append(word)
        if len(out) >= topk:
            break
    return out


# ----------------------------------------------------------- entity hints
def detect_names(texts: Sequence[str], roster: Iterable[str] = ()) -> list[str]:
    """Guess participant names from speaking verbs, mentions and the roster."""
    counts: dict[str, int] = {}
    roster_list = [r.strip() for r in roster if r and r.strip()]
    for name in roster_list:
        counts[name] = counts.get(name, 0) + 3
    for text in texts:
        for matcher in (SPEAK_VERB, NAME_COLON, SELF_INTRO):
            for match in matcher.finditer(text):
                name = match.group(1)
                if not _plausible_name(name):
                    continue
                counts[name] = counts.get(name, 0) + 1
    return [n for n, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 2 or n in roster_list]


def _plausible_name(name: str) -> bool:
    if len(name) < 2 or len(name) > 4:
        return False
    if name in NAME_BLOCKLIST:
        return False
    if any(ch in "的了是在和与就都也而或你我他她它们这那" for ch in name):
        return False
    return bool(re.fullmatch(rf"[{CJK}]{{2,4}}", name))


def extract_owner(sentence: str, names: Sequence[str] = ()) -> str:
    patterns = [
        rf"(?:由|请|让|叫|安排|麻烦)\s*([{CJK}]{{2,4}})\s*(?:来)?(?:负责|跟进|落实|推进|完成|确认|对接|输出|整理|提交|安排|测试|开发|设计)",
        rf"([{CJK}]{{2,4}})\s*(?:负责|来负责|跟进|落实|推进|牵头)",
        rf"(?:负责人|责任人|owner)\s*(?:是|为|：|:)\s*([{CJK}]{{2,4}})",
    ]
    for pattern in patterns:
        match = re.search(pattern, sentence)
        if match:
            name = match.group(1)
            if _plausible_name(name) and name not in NAME_BLOCKLIST:
                return name
    head = NAME_COLON.match(sentence)
    if head and _plausible_name(head.group(1)):
        return head.group(1)
    for name in names:  # fall back to any known participant mentioned twice
        if name in sentence and len(name) >= 2 and name not in NAME_BLOCKLIST:
            if sentence.count(name) >= 1 and re.search(r"负责|跟进|完成|对接", sentence):
                return name
    return ""


def extract_due(sentence: str, base: date | None = None) -> tuple[str, str]:
    """Return (spoken phrase, resolved ISO date or '')."""
    base = base or date.today()
    match = re.search(
        r"(本|这)?周[一二三四五六日天]|下+周[一二三四五六日天]|本月底|月底|月末|下个?月[初底]|"
        r"(?:\d{1,2}月)?\d{1,2}[日号](?:之前|前)?|\d{1,2}月\d{1,2}[日号]|明后天|明天|后天|今天|今日|尽快|"
        r"在此之前|之前|本周内|这周内|下周内|月底前",
        sentence,
    )
    if not match:
        return "", ""
    phrase = match.group(0)
    resolved = resolve_date(phrase, base)
    return phrase, resolved


def resolve_date(phrase: str, base: date | None = None) -> str:
    base = base or date.today()
    phrase = phrase.strip().replace("为止", "")
    if not phrase:
        return ""
    if phrase in ("尽快", "之前", "在此之前", "尽早"):
        return ""

    phrase = re.sub(r"(?:之前|以前|前|之内|以内|内)$", "", phrase)
    phrase = phrase.lstrip("在到")

    match = re.fullmatch(r"(本|这)?周([一二三四五六日天])", phrase)
    if match:
        delta = (_WEEK_CN[match.group(2)] - base.weekday()) % 7
        return (base + timedelta(days=delta)).isoformat()
    match = re.fullmatch(r"下+周([一二三四五六日天])", phrase)
    if match:
        delta = (_WEEK_CN[match.group(1)] - base.weekday()) % 7 + 7
        return (base + timedelta(days=delta)).isoformat()
    match = re.fullmatch(r"(本|这)月(\d{1,2})[日号]", phrase)
    if match:
        found = _safe_date(base.year, base.month, int(match.group(2)))
        return found.isoformat() if found else ""
    match = re.fullmatch(r"(\d{1,2})月(\d{1,2})[日号]", phrase)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        year = base.year if month >= base.month else base.year + 1
        found = _safe_date(year, month, day)
        return found.isoformat() if found else ""
    match = re.fullmatch(r"(\d{1,2})[日号]", phrase)
    if match:
        found = _safe_date(base.year, base.month, int(match.group(1)))
        return found.isoformat() if found else ""
    if re.search(r"(本|这)?月底|月末", phrase):
        nxt = (base.replace(day=28) + timedelta(days=4)).replace(day=1)
        return (nxt - timedelta(days=1)).isoformat()
    match = re.fullmatch(r"下个?月(初|底)", phrase)
    if match:
        first = (base.replace(day=28) + timedelta(days=4)).replace(day=1)
        if match.group(1) == "初":
            return first.isoformat()
        after = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        return (after - timedelta(days=1)).isoformat()
    if phrase.startswith("明"):
        return (base + timedelta(days=1)).isoformat()
    if phrase.startswith("后"):
        return (base + timedelta(days=2)).isoformat()
    if phrase in ("今天", "今日", "当天"):
        return base.isoformat()
    return ""


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=256)
def _cached_keywords(text: str, topk: int) -> tuple[str, ...]:
    return tuple(keywords(text, topk))


# Public aliases used by the minutes analyser.
CUE_DECISION = _CUE_DECISION
CUE_REQUIREMENT = _CUE_REQUIREMENT
CUE_ACTION = _CUE_ACTION
CUE_RISK = _CUE_RISK
CUE_HIGH = _CUE_HIGH
CUE_LOW = _CUE_LOW