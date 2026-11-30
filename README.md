# Claude Reactions

You play the content, Claude roasts it out loud. Runs on your **Claude Code login** — no API key.

## Setup (once)

1. Claude Code installed and logged in: run `claude` once in a terminal.
2. `./run.sh`
3. macOS will ask for permissions the first time. Grant them to your **terminal app** (Terminal / iTerm) in
   System Settings → Privacy & Security:
   - **Accessibility** + **Input Monitoring** → global hotkeys
   - **Screen Recording** → screenshots
   Then quit and reopen the terminal and run `./run.sh` again.

## Live mode (default): `./run.sh`

Play anything (YouTube, code, tweets). Hotkeys work from any app:

| Hotkey (Ctrl+Option) | Action |
|---|---|
| **R** | React to current screen (screenshot → Claude → spoken aloud) |
| **M** | Mute/unmute voice, cuts off current line |
| **1 / 2 / 3 / 4** | Persona: cynical / hype / technical / confused |
| **T** | Save transcript |
| **Q** | Quit (auto-saves transcript) |

Transcripts and screenshots go to `clips/`. The transcript is timestamped, which helps with editing and video descriptions.

## Recording the video

Use **OBS (free)** and set its own hotkeys in Settings → Hotkeys:
- Start/Stop Recording, Pause/Unpause Recording
- Sources: Display Capture + your mic + **Desktop Audio** (so Claude's voice is recorded).
  On macOS 13+, OBS captures system audio natively via "macOS Screen Capture".

Or for zero setup: QuickTime → New Screen Recording (Cmd+Shift+5), choose your mic in Options. Note this does **not** capture Claude's voice unless you route system audio.

## Upload mode: `./run.sh app`

Streamlit app in the browser. Upload a video file, scrub to a frame, click **React**.

## Tuning (.env)

- `CLAUDE_MODEL=haiku` → faster reactions. `sonnet` is the default; `opus` is funnier but slower.
- `SAY_VOICE=Daniel` → change voice (`say -v ?` to list). `SAY_RATE=220` → faster speech.
- Personas live in `REACTION_TEMPLATES` in `claude_reactions.py`. Edit them freely; this is where the comedy is.

## Known limits

- **Latency is about 5–15s per reaction.** Each reaction starts a Claude Code session. Hit R a few seconds *before* the punchline, or pause the video while Claude thinks, then cut the gap in editing.
- Every reaction counts toward your Claude plan usage limits.
- Screenshots capture the primary monitor only.
