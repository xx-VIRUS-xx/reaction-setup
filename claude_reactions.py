"""
Claude reactions via the Claude Code CLI (headless `claude -p`).
Runs on your Claude subscription — no Anthropic API key needed.
Requires: `claude` on PATH and logged in (run `claude` once interactively).
"""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from dotenv import load_dotenv

# Load .env here, before the os.getenv calls below run at import time.
load_dotenv(Path(__file__).with_name(".env"))

REACTION_TEMPLATES = {
    "cynical": "You're a jaded senior engineer. Brutally honest, dark humor, sarcastic but clever.",
    "hype": "You're an over-caffeinated crypto/trading bro. Slang, drama, maximum energy.",
    "technical": "You're a production AI systems expert. Call out architecture, efficiency, gotchas. Witty.",
    "confused": "You have no idea what you're looking at. Honest confusion, dumb questions, self-aware.",
}

CLAUDE_BIN = os.getenv("CLAUDE_BIN", "claude")
# Claude Code model alias: "sonnet" (default), "haiku" (faster), "opus"
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "sonnet")
TIMEOUT_SEC = int(os.getenv("CLAUDE_TIMEOUT_SEC", "60"))


_SENTENCE_END = re.compile(r'[.!?]["\')\]]*\s')
_CLAUSE_END = re.compile(r'[,;:]\s')
MIN_CLAUSE_WORDS = 5   # don't speak tiny fragments like "Well,"


def _pop_chunk(buf: str):
    """Split off the first speakable piece (a sentence, or a clause of 5+ words) from buf."""
    m = _SENTENCE_END.search(buf)
    if m:
        return buf[:m.end()], buf[m.end():]
    for m in _CLAUSE_END.finditer(buf):
        if len(buf[:m.end()].split()) >= MIN_CLAUSE_WORDS:
            return buf[:m.end()], buf[m.end():]
    return None


def check_claude_cli() -> Optional[str]:
    """Return an error message if the Claude Code CLI isn't usable, else None."""
    if not shutil.which(CLAUDE_BIN):
        return (f"`{CLAUDE_BIN}` not found on PATH. Install Claude Code and run `claude` "
                "once to log in, or set CLAUDE_BIN in .env to its full path.")
    return None


class ClaudeReactionEngine:
    """Gets short reactions to a frame by shelling out to `claude -p`."""

    def __init__(self, api_key: Optional[str] = None):  # api_key kept for compatibility, unused
        self.conversation_history = []
        # Isolated working dir so Claude Code doesn't pick up project files/CLAUDE.md
        self.workdir = tempfile.mkdtemp(prefix="reactions_")

    def _build_prompt(self, image_path: str, style: str, context: str) -> str:
        persona = REACTION_TEMPLATES.get(style, REACTION_TEMPLATES["cynical"])
        prompt = (
            "You are co-hosting a funny YouTube reaction video. "
            f"Persona: {persona}\n\n"
            f"Look at the screenshot at {image_path} (use the Read tool), then react to it.\n"
            "Rules: ONE short sentence (under 20 words), spoken out loud, no preamble, no 'I see', no emojis, "
            "no markdown. Output ONLY the reaction line."
        )
        if context:
            prompt += f"\n\nYour previous reactions (don't repeat jokes):\n{context}"
        return prompt

    def react_to_image_file(self, image_path: str, prompt_template: str = "cynical",
                            context_so_far: str = "",
                            on_chunk: Optional[Callable[[str], None]] = None) -> str:
        """Return the reaction. If on_chunk is given, it is called with each sentence/clause
        as soon as it streams in (so it can be spoken while the rest is still generating)."""
        err = check_claude_cli()
        if err:
            raise RuntimeError(err)

        image_path = os.path.abspath(image_path)
        cmd = [
            CLAUDE_BIN, "-p", self._build_prompt(image_path, prompt_template, context_so_far),
            "--model", CLAUDE_MODEL,
            "--allowedTools", "Read",
            "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            # The screenshot lives outside the isolated cwd; headless mode denies reads there.
            "--add-dir", os.path.dirname(image_path),
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, cwd=self.workdir)
        timed_out = []

        def _kill():
            timed_out.append(True)
            proc.kill()

        timer = threading.Timer(TIMEOUT_SEC, _kill)
        timer.start()

        parts, buf, noise = [], "", []
        after_read = False   # only speak text produced after the Read tool result
        result_text = ""
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    noise.append(line)
                    continue
                kind = event.get("type")
                if kind == "user":              # tool result: anything said before is preamble
                    after_read, parts, buf = True, [], ""
                elif kind == "result":
                    result_text = event.get("result") or ""
                elif kind == "stream_event":
                    ev = event.get("event", {})
                    delta = ev.get("delta", {})
                    if ev.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                        parts.append(delta["text"])
                        if on_chunk and after_read:
                            buf += delta["text"]
                            while (popped := _pop_chunk(buf)):
                                chunk, buf = popped
                                on_chunk(chunk.strip('"'))
            proc.wait()
        finally:
            timer.cancel()

        if timed_out:
            raise RuntimeError(f"Claude Code took longer than {TIMEOUT_SEC}s")
        if proc.returncode != 0:
            raise RuntimeError(f"Claude Code error: {(result_text or ' '.join(noise)).strip()[:500]}")

        reaction = "".join(parts).strip().strip('"') or result_text.strip().strip('"')
        if not reaction:
            raise RuntimeError("Claude Code returned an empty response")
        if on_chunk:  # whatever is left (or everything, if nothing streamed after the Read)
            rest = buf.strip().strip('"') if after_read and parts else reaction
            if rest:
                on_chunk(rest)

        self.conversation_history.append({"timestamp": None, "reaction": reaction})
        return reaction

    def get_reaction(self, frame_b64: str, context_so_far: str = "",
                     prompt_template: str = "cynical") -> str:
        """Same interface as before: takes a base64 JPEG frame."""
        path = os.path.join(self.workdir, "frame.jpg")
        with open(path, "wb") as f:
            f.write(base64.b64decode(frame_b64))
        return self.react_to_image_file(path, prompt_template, context_so_far)

    def get_conversation_context(self) -> str:
        return "\n".join(f"- {r['reaction']}" for r in self.conversation_history[-3:])

    def reset_conversation(self):
        self.conversation_history = []

    def get_available_styles(self):
        return list(REACTION_TEMPLATES.keys())
