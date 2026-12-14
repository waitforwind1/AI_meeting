"""Command-line helper: transcribe an audio file and print / save minutes.

Examples:
    python -m appmeeting.cli transcribe meeting.wav -o meeting.md
    python -m appmeeting.cli transcribe meeting.wav --model small --json
    python -m appmeeting.cli models
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .asr import ASREngine
from .config import Config, human_duration
from .minutes import analyze, to_markdown, to_plain_text
from .models import MODELS, ModelDownloader


def _transcribe(args) -> int:
    cfg = Config()
    if args.model:
        cfg.set("model_size", args.model)
    engine = ASREngine(cfg)
    size = str(cfg.get("model_size", "small"))
    downloader = ModelDownloader(cfg)
    if not downloader.is_ready(size):
        print(f"模型 {size} 未下载，正在下载…")
        downloader.download(size, progress=lambda d, t, n: print(f"\r{d * 100 // max(t, 1)}% {n}", end="", flush=True))
        print()
    audio = Path(args.audio)
    if not audio.exists():
        print(f"文件不存在：{audio}", file=sys.stderr)
        return 2
    print(f"加载模型 {size}…")
    engine.load(size)
    print("开始转写…")
    result = engine.transcribe_file(
        audio,
        language=args.language or str(cfg.get("language", "zh")),
        progress=lambda v: print(f"\r{v * 100:5.1f}%", end="", flush=True),
    )
    print()
    title = args.title or audio.stem
    meta = {
        "title": title,
        "created_at": datetime.now().replace(microsecond=0).isoformat(),
        "duration": result.get("duration", 0),
        "model": size,
    }
    minutes = analyze(result["segments"], meta)
    if args.json:
        print(json.dumps({"transcript": result, "minutes": minutes}, ensure_ascii=False, indent=2))
        return 0
    text = to_markdown(minutes, meta, include_transcript=not args.no_transcript, segments=result["segments"])
    if args.output:
        out = Path(args.output)
        out.write_text(text, encoding="utf-8")
        print(f"已写入 {out}（时长 {human_duration(result.get('duration', 0))}，{len(result['segments'])} 段）")
    else:
        print(text)
    return 0


def _models(_args) -> int:
    cfg = Config()
    downloader = ModelDownloader(cfg)
    print(f"模型目录：{cfg.models_dir}")
    for size, info in MODELS.items():
        state = "已下载" if downloader.is_ready(size) else "未下载"
        print(f"  {size:<8} {info['label']:<14} {state:<6} 约 {info['size_mb']} MB")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="appmeeting", description="AI 会议纪要 · 命令行工具")
    sub = parser.add_subparsers(dest="command", required=True)

    transcribe = sub.add_parser("transcribe", help="转写音频并生成会议纪要")
    transcribe.add_argument("audio", help="音频文件（wav/mp3/m4a 等）")
    transcribe.add_argument("-o", "--output", help="输出的 Markdown 文件，省略则打印到终端")
    transcribe.add_argument("--model", choices=list(MODELS), help="覆盖配置中的模型")
    transcribe.add_argument("--language", help="识别语言，默认读取配置（zh）")
    transcribe.add_argument("--title", help="会议标题")
    transcribe.add_argument("--json", action="store_true", help="输出 JSON")
    transcribe.add_argument("--no-transcript", action="store_true", help="导出时不包含逐字稿")
    transcribe.set_defaults(func=_transcribe)

    models = sub.add_parser("models", help="查看模型下载状态")
    models.set_defaults(func=_models)

    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())