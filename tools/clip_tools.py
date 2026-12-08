"""Reusable steps of the clipping pipeline, as one small CLI.

  python tools/clip_tools.py moments URL                      -> JSON of clip-worthy moments (Gemini)
  python tools/clip_tools.py tts SCRIPT OUT_DIR [--model M]   -> one wav per CLAUDE line (Gemini TTS)
  python tools/clip_tools.py mix SCRIPT RAW_DIR TTS_DIR OUT_DIR [--you-dir D]
                                                              -> clips that freeze while a voice line plays
  python tools/clip_tools.py hook IN_DIR HOOK_WAV OUT_DIR     -> prepend a hook to every clip

SCRIPT format (see clips/script2.md):  "## Clip N - ..." then "- m:ss CLAUDE: text" / "- m:ss YOU: text".
Needs GEMINI_API_KEY in .env (never printed) and ffmpeg at /opt/homebrew/bin or on PATH.
"""

import argparse
import base64
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
LINE = re.compile(r"^- (\d+):(\d+) (CLAUDE|YOU): (.+)$", re.M)
TTS_LITE, TTS_FULL = "gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts"


def _client():
    from google import genai
    key = dotenv_values(ROOT / ".env").get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("GEMINI_API_KEY missing in .env")
    return genai.Client(api_key=key)


def _alarm(seconds):
    def boom(*_):
        raise TimeoutError(f"hard {seconds}s timeout")
    signal.signal(signal.SIGALRM, boom)
    signal.alarm(seconds)


def parse_script(path):
    """-> {clip_number: [(cue_seconds, 'CLAUDE'|'YOU', text, line_index)]}"""
    out = {}
    for n, sec in enumerate(re.split(r"^## Clip ", Path(path).read_text(), flags=re.M)[1:], 1):
        out[n] = [(int(m) * 60 + int(s), who, t, i) for i, (m, s, who, t) in enumerate(LINE.findall(sec))]
    return out


def duration(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout)


# ---------------------------------------------------------------- moments
def cmd_moments(a):
    from google.genai import types
    prompt = ("Watch this video (picture and audio). I want to make short, chill clips from it, with two people "
              "(a human and an AI) talking over each clip like a casual podcast.\n\nReturn JSON with:\n"
              "- title, channel (if known), total_duration (MM:SS), one_line_summary\n"
              "- moments: the 6 best clip-worthy moments, each with start and end (MM:SS, 20-60 seconds long), hook, "
              "whats_said (short paraphrase of the speech, or \"music/no speech\"), visual, commentary_angle\n"
              "Use exact MM:SS timestamps from the video.")
    for attempt in range(4):
        _alarm(180)
        try:
            r = _client().models.generate_content(
                model="gemini-3.5-flash",
                contents=types.Content(parts=[types.Part(file_data=types.FileData(file_uri=a.url)),
                                              types.Part(text=prompt)]),
                config=types.GenerateContentConfig(response_mime_type="application/json"))
            signal.alarm(0)
            print(json.dumps(json.loads(r.text), indent=2, ensure_ascii=False))
            return
        except Exception as e:
            signal.alarm(0)
            print(f"attempt {attempt + 1} failed: {type(e).__name__}", file=sys.stderr)
            time.sleep(5)
    sys.exit("moment finder failed")


# -------------------------------------------------------------------- tts
def cmd_tts(a):
    """Plain text only: the model reads any style instruction aloud."""
    client, out_dir = _client(), Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    for n, lines in parse_script(a.script).items():
        for cue, who, text, i in lines:
            out = out_dir / f"g_c{n}_{i}.wav"
            if who != "CLAUDE" or out.exists():
                continue
            ok = False
            for attempt in range(a.retries):
                model = a.model or (TTS_LITE if attempt < a.retries - 2 or not a.fallback else TTS_FULL)
                _alarm(40)
                try:
                    r = client.interactions.create(
                        model=model, input=text, response_modalities=["audio"],
                        generation_config={"speech_config": [{"voice": a.voice}]}, api_version="v1beta")
                    out.write_bytes(base64.b64decode(r.output_audio.data))
                    signal.alarm(0)
                    print(f"clip {n} line {i} ok ({model})", flush=True)
                    ok = True
                    break
                except Exception as e:
                    signal.alarm(0)
                    print(f"clip {n} line {i} retry {attempt + 1}: {type(e).__name__}", flush=True)
                    time.sleep(3)
            if not ok:
                failed.append((n, i))
            time.sleep(2)
    if failed:
        print("FAILED lines (not voiced):", failed)


# -------------------------------------------------------------------- mix
def cmd_mix(a):
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for n, lines in parse_script(a.script).items():
        raw = Path(a.raw_dir) / f"clip{n}.mp4"
        if not raw.exists():
            continue
        items = []
        for cue, who, text, i in lines:
            w = Path(a.tts_dir) / f"g_c{n}_{i}.wav" if who == "CLAUDE" else Path(a.you_dir or "/nonexistent") / f"you_{n}_{i}.wav"
            if w.exists():
                items.append((cue, w, duration(w) + 0.35))
            elif who == "CLAUDE":
                print(f"clip {n}: MISSING voice line {i}")
        items.sort()
        if not items:
            print(f"clip {n}: no voice lines, skipped")
            continue
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", str(raw)]
        for _, w, _ in items:
            cmd += ["-i", str(w)]
        fc, segs, prev, shift, mix = "", "", 0.0, 0.0, ""
        for k, (cue, w, d) in enumerate(items):
            fc += (f"[0:v]trim={prev}:{cue},setpts=PTS-STARTPTS[pv{k}];"
                   f"[0:a]atrim={prev}:{cue},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo[pa{k}];"
                   f"[0:v]trim={cue}:{cue + 0.05},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={d}[fv{k}];"
                   f"anullsrc=r=44100:cl=stereo,atrim=0:{d}[fa{k}];")
            segs += f"[pv{k}][pa{k}][fv{k}][fa{k}]"
            ms = int((cue + shift) * 1000)
            fc += f"[{k + 1}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[vo{k}];"
            mix += f"[vo{k}]"
            shift, prev = shift + d, cue
        fc += (f"[0:v]trim={prev},setpts=PTS-STARTPTS[pvE];"
               f"[0:a]atrim={prev},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo[paE];")
        segs += "[pvE][paE]"
        fc += f"{segs}concat=n={2 * len(items) + 1}:v=1:a=1[v][oa];[oa]{mix}amix=inputs={len(items) + 1}:normalize=0:duration=first[a]"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "21", "-c:a", "aac",
                str(out_dir / f"clip{n}_paused_gemini.mp4")]
        subprocess.run(cmd, check=True)
        print(f"clip {n} ok: {len(items)} pauses, +{shift:.1f}s")


# ------------------------------------------------------------------- hook
def cmd_hook(a):
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    d = duration(a.hook_wav)
    ms = int(d * 1000)
    for src in sorted(glob.glob(str(Path(a.in_dir) / "clip*_paused_gemini.mp4"))):
        n = re.search(r"clip(\d+)_", src).group(1)
        fc = (f"[0:v]tpad=start_mode=clone:start_duration={d}[v];"
              f"[0:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[oa];"
              f"[oa][1:a]amix=inputs=2:normalize=0:duration=longest[a]")
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", src, "-i", a.hook_wav, "-filter_complex", fc,
                        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "21", "-c:a", "aac",
                        str(out_dir / f"clip{n}.mp4")], check=True)
        print(f"clip {n} hooked (+{d:.1f}s)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("moments"); s.add_argument("url"); s.set_defaults(fn=cmd_moments)
    s = sub.add_parser("tts"); s.add_argument("script"); s.add_argument("out_dir")
    s.add_argument("--model", help="force one model (default: lite first, regular only as last resort)")
    s.add_argument("--voice", default="Kore"); s.add_argument("--retries", type=int, default=8)
    s.add_argument("--no-fallback", dest="fallback", action="store_false"); s.set_defaults(fn=cmd_tts)
    s = sub.add_parser("mix"); s.add_argument("script"); s.add_argument("raw_dir"); s.add_argument("tts_dir")
    s.add_argument("out_dir"); s.add_argument("--you-dir"); s.set_defaults(fn=cmd_mix)
    s = sub.add_parser("hook"); s.add_argument("in_dir"); s.add_argument("hook_wav"); s.add_argument("out_dir")
    s.set_defaults(fn=cmd_hook)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
