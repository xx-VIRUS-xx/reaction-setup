"""
LIVE MODE — react to whatever is on your screen, with voice.

Play any video/page normally. Press a global hotkey -> screenshot -> Claude Code
reacts -> reaction is spoken aloud (macOS `say`) and logged to the transcript.

Hotkeys (Ctrl+Option on Mac / Ctrl+Alt elsewhere):
  Ctrl+Opt+R   React to current screen
  Ctrl+Opt+M   Mute / unmute Claude's voice (also stops current speech)
  Ctrl+Opt+1-4 Persona: 1 cynical, 2 hype, 3 technical, 4 confused
  Ctrl+Opt+T   Save transcript now
  Ctrl+Opt+Q   Quit (auto-saves transcript)

Recording is handled by OBS/QuickTime — see README "Live mode".
"""

import os
import platform
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime

import mss
from dotenv import load_dotenv
from PIL import Image
from pynput import keyboard

from claude_reactions import ClaudeReactionEngine, check_claude_cli

load_dotenv()

OUT_DIR = os.getenv("OUTPUT_DIR", "./clips")
VOICE = os.getenv("SAY_VOICE", "")          # e.g. "Daniel", "Samantha"; `say -v ?` lists voices
VOICE_RATE = os.getenv("SAY_RATE", "200")   # words per minute
MAX_WIDTH = int(os.getenv("SCREENSHOT_MAX_WIDTH", "1280"))  # downscale for faster reactions
STYLES = ["cynical", "hype", "technical", "confused"]


class LiveReactor:
    def __init__(self):
        self.engine = ClaudeReactionEngine()
        self.style = os.getenv("REACTION_PROMPT_STYLE", "cynical")
        self.muted = False
        self.busy = threading.Lock()
        self.speech_proc = None
        self.speech_q = queue.Queue()
        self.speech_gen = 0
        threading.Thread(target=self._speech_worker, daemon=True).start()
        self.session_start = time.time()
        self.transcript = []
        os.makedirs(os.path.join(OUT_DIR, "screenshots"), exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.transcript_path = os.path.join(OUT_DIR, f"live_transcript_{stamp}.txt")

    # ---------- helpers ----------
    def _elapsed(self) -> str:
        s = int(time.time() - self.session_start)
        return f"{s // 60:02d}:{s % 60:02d}"

    def _screenshot(self) -> str:
        path = os.path.join(OUT_DIR, "screenshots", f"live_{int(time.time())}.jpg")
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[1])  # primary monitor
        img = Image.frombytes("RGB", shot.size, shot.rgb)
        if img.width > MAX_WIDTH:  # Retina captures are huge; smaller uploads faster
            img = img.resize((MAX_WIDTH, round(img.height * MAX_WIDTH / img.width)), Image.LANCZOS)
        img.save(path, format="JPEG", quality=80)
        return os.path.abspath(path)

    def _speak(self, text: str):
        """Queue text; chunks are spoken in order, so we can talk while Claude is still writing."""
        if not self.muted:
            self.speech_q.put((self.speech_gen, text))

    def _speech_worker(self):
        while True:
            gen, text = self.speech_q.get()
            if gen != self.speech_gen or self.muted:   # stale (stopped/muted since queued)
                continue
            if shutil.which("say"):                       # macOS
                cmd = ["say", "-r", VOICE_RATE] + (["-v", VOICE] if VOICE else []) + [text]
            elif shutil.which("espeak"):                  # Linux
                cmd = ["espeak", text]
            else:
                continue
            self.speech_proc = subprocess.Popen(cmd)
            self.speech_proc.wait()

    def _stop_speech(self):
        self.speech_gen += 1                              # invalidates everything queued
        if self.speech_proc and self.speech_proc.poll() is None:
            self.speech_proc.terminate()

    # ---------- actions ----------
    def react(self):
        if not self.busy.acquire(blocking=False):
            print("  (still thinking about the last one...)")
            return
        def run():
            try:
                ts = self._elapsed()
                print(f"[{ts}] 📸 capturing... ({self.style})")
                path = self._screenshot()
                self._stop_speech()                 # cut off the previous reaction
                t0 = time.time()
                first = []

                def on_chunk(chunk):
                    if not first:
                        first.append(time.time() - t0)
                        print(f"[{ts}] 🔊 first words after {first[0]:.1f}s")
                    self._speak(chunk)

                line = self.engine.react_to_image_file(
                    path, self.style, self.engine.get_conversation_context(), on_chunk=on_chunk)
                print(f"[{ts}] 🤖 ({time.time() - t0:.1f}s) {line}\n")
                self.transcript.append(f"[{ts}] ({self.style}) {line}")
            except Exception as e:
                print(f"  ❌ {e}")
            finally:
                self.busy.release()
        threading.Thread(target=run, daemon=True).start()

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted:
            self._stop_speech()
        print(f"  🔇 voice {'muted' if self.muted else 'on'}")

    def set_style(self, i: int):
        self.style = STYLES[i]
        print(f"  🎭 persona: {self.style}")

    def save_transcript(self):
        with open(self.transcript_path, "w") as f:
            f.write("\n".join(self.transcript) + "\n")
        print(f"  💾 transcript -> {self.transcript_path}")

    def quit(self):
        self._stop_speech()
        if self.transcript:
            self.save_transcript()
        print("bye")
        os._exit(0)


# macOS virtual key codes (physical keys) — Option changes typed chars (Opt+R = '®'),
# so we match the physical key instead of the character.
MAC_VK = {15: "r", 46: "m", 17: "t", 12: "q", 18: "1", 19: "2", 20: "3", 21: "4"}
IS_MAC = platform.system() == "Darwin"
CTRL_KEYS = {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}
ALT_KEYS = {keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r}


def resolve(key):
    """Map a pynput key event to 'r', 'm', '1', ... regardless of modifiers."""
    if not isinstance(key, keyboard.KeyCode):
        return None
    vk = getattr(key, "vk", None)
    if IS_MAC and vk in MAC_VK:
        return MAC_VK[vk]
    if key.char:
        c = key.char
        if len(c) == 1 and ord(c) < 32:          # Ctrl+letter -> control char
            c = chr(ord(c) + 96)
        return c.lower()
    if vk and (48 <= vk <= 57 or 65 <= vk <= 90):  # Windows-style vk
        return chr(vk).lower()
    return None


def main():
    debug = "--debug" in sys.argv
    err = check_claude_cli()
    if err and not debug:
        print(f"❌ {err}")
        return

    r = LiveReactor()
    actions = {"r": r.react, "m": r.toggle_mute, "t": r.save_transcript,
               "1": lambda: r.set_style(0), "2": lambda: r.set_style(1),
               "3": lambda: r.set_style(2), "4": lambda: r.set_style(3)}

    # ---- terminal raw mode (so plain keys work in this window) ----
    old_tty = None
    if sys.stdin.isatty():
        import termios, tty
        old_tty = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())

    def restore_tty():
        if old_tty is not None:
            import termios
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_tty)

    def do_quit():
        restore_tty()
        r.quit()

    # ---- global hotkey listener ----
    mods, held = set(), set()

    def on_press(key):
        if key in CTRL_KEYS:
            mods.add("ctrl"); return
        if key in ALT_KEYS:
            mods.add("alt"); return
        k = resolve(key)
        if debug:
            print(f"  [key] {key!r} vk={getattr(key, 'vk', None)} -> {k!r} mods={sorted(mods)}")
        if not k or k in held:      # ignore auto-repeat while held
            return
        held.add(k)
        if {"ctrl", "alt"} <= mods:
            if k == "q":
                do_quit()
            elif k in actions:
                actions[k]()

    def on_release(key):
        if key in CTRL_KEYS:
            mods.discard("ctrl")
        elif key in ALT_KEYS:
            mods.discard("alt")
        else:
            held.discard(resolve(key))

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.start()
    time.sleep(0.3)
    trusted = getattr(listener, "IS_TRUSTED", True)

    m = "Ctrl+Opt" if IS_MAC else "Ctrl+Alt"
    print(f"""
🎬 LIVE MODE — persona: {r.style}{'   [DEBUG: printing every key]' if debug else ''}
  GLOBAL (any app):   {m}+R react   {m}+M mute   {m}+1..4 persona   {m}+T save   {m}+Q quit
  THIS WINDOW:        r react   m mute   1-4 persona   t save   q quit
""")
    if IS_MAC and not trusted:
        print("""⚠️  macOS is BLOCKING global hotkeys for this terminal.
   System Settings → Privacy & Security → enable your terminal app under BOTH
   'Accessibility' and 'Input Monitoring', then fully quit (Cmd+Q) and reopen the terminal.
   Until then, the THIS WINDOW keys above still work.
""")
    if debug:
        print("Press keys anywhere. No [key] lines appearing = permissions problem.\n")

    # ---- terminal key loop (works with zero permissions) ----
    try:
        while True:
            ch = sys.stdin.read(1) if old_tty is not None else input().strip()[:1]
            ch = (ch or "").lower()
            if ch == "q":
                do_quit()
            elif ch in actions:
                actions[ch]()
    except (KeyboardInterrupt, EOFError):
        do_quit()


if __name__ == "__main__":
    main()
