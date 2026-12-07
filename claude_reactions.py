"""
Claude reactions via the Claude Code CLI (headless `claude -p`).
Runs on your Claude subscription — no Anthropic API key needed.
Requires: `claude` on PATH and logged in (run `claude` once interactively).
"""

import base64
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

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
                            context_so_far: str = "") -> str:
        err = check_claude_cli()
        if err:
            raise RuntimeError(err)

        image_path = os.path.abspath(image_path)
        cmd = [
            CLAUDE_BIN, "-p", self._build_prompt(image_path, prompt_template, context_so_far),
            "--model", CLAUDE_MODEL,
            "--allowedTools", "Read",
            "--output-format", "text",
            # The screenshot lives outside the isolated cwd; headless mode denies reads there.
            "--add-dir", os.path.dirname(image_path),
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True,
                                    timeout=TIMEOUT_SEC, cwd=self.workdir)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Claude Code took longer than {TIMEOUT_SEC}s")

        if result.returncode != 0:
            raise RuntimeError(f"Claude Code error: {(result.stderr or result.stdout).strip()[:500]}")

        reaction = result.stdout.strip().strip('"')
        if not reaction:
            raise RuntimeError("Claude Code returned an empty response")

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
