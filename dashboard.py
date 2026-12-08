"""
Clipping Studio: a local dashboard for the clip -> voice -> upload pipeline.

  ./run.sh dashboard      (serves http://127.0.0.1:8502, localhost only)

It reads the real files under clips/ (so it always shows what is on disk), keeps a request queue in
clips/queue.json, and can start a headless Claude worker for a queued URL. Uploading to YouTube
needs the browser (Claude in Chrome), so uploads stay a step you ask Claude Code for.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
CLIPS = ROOT / "clips"
THUMBS = CLIPS / ".thumbs"
LOGS = CLIPS / ".logs"
JOBS_F, QUEUE_F, UPLOADS_F = CLIPS / "jobs.json", CLIPS / "queue.json", CLIPS / "uploads.json"
TEMPLATE = ROOT / "tools" / "worker_prompt.md"
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
CLAUDE_LINE = re.compile(r"^- \d+:\d+ CLAUDE: ", re.M)
YT_ID = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})")
load_dotenv(ROOT / ".env")

st.set_page_config(page_title="Clipping Studio", page_icon="🎞️", layout="wide")


# ------------------------------------------------------------------ storage
def load(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def pid_alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def queue_as_job(q):
    ns = f"w_req_{q['video_id']}"
    return {"id": q["id"], "name": f"Request: {q['video_id']}", "kind": "request", "url": q["url"],
            "source": f"{ns}/source/source.mp4", "out": f"{ns}/out", "preview": f"{ns}/preview",
            "final": f"{ns}/final", "script": f"{ns}/script.md", "manifest": f"{ns}/final/manifest.json",
            "skip": [6], "queue": q, "license": "not checked", "status": q.get("status", "queued")}


def all_jobs():
    return load(JOBS_F, []) + [queue_as_job(q) for q in load(QUEUE_F, [])]


# ------------------------------------------------------------ stage detection
def files(job, key, pattern):
    d = CLIPS / job[key]
    return sorted(d.glob(pattern)) if d.is_dir() else []


def clip_no(p):
    m = re.search(r"clip(\d+)", p.name)
    return int(m.group(1)) if m else -1


def final_clips(job):
    cands = [p for p in files(job, "final", "clip*.mp4") if "_up" not in p.stem and clip_no(p) not in job["skip"]]
    hooked = [p for p in cands if p.stem.endswith("_hook")]
    return sorted(hooked or cands, key=clip_no)


def expected_voice_lines(job):
    sp = CLIPS / job["script"]
    if not sp.exists():
        return 0
    n = 0
    for i, sec in enumerate(re.split(r"^## Clip ", sp.read_text(), flags=re.M)[1:], 1):
        if i not in job["skip"]:
            n += len(CLAUDE_LINE.findall(sec))
    return n


def uploads_for(job):
    return [u for u in load(UPLOADS_F, {}).get("uploads", []) if u["job"] == job["id"]]


def stages(job):
    src = (CLIPS / job["source"]).exists()
    cut = [p for p in files(job, "out", "clip*.mp4") if clip_no(p) not in job["skip"]]
    voiced = len([p for p in files(job, "preview", "g_c*.wav") if clip_no(Path(p.name.replace("g_c", "clip"))) not in job["skip"]])
    expected = expected_voice_lines(job)
    mixed = [p for p in files(job, "preview", "clip*_paused_gemini.mp4") if clip_no(p) not in job["skip"]]
    final = final_clips(job)
    manifest = job.get("manifest") and (CLIPS / job["manifest"]).exists()
    up = uploads_for(job)
    n = max(len(cut), 1)
    return [
        ("Source", src, "downloaded" if src else "waiting"),
        ("Cut", bool(cut), f"{len(cut)} clips"),
        ("Script", (CLIPS / job["script"]).exists(), "written" if (CLIPS / job["script"]).exists() else "waiting"),
        ("Voice", expected > 0 and voiced >= expected, f"{voiced}/{expected} lines"),
        ("Mixed", bool(cut) and len(mixed) >= len(cut), f"{len(mixed)}/{len(cut)} clips"),
        ("Hook", bool(cut) and len(final) >= len(cut), f"{len(final)}/{len(cut)} clips"),
        ("Manifest", bool(manifest) or job["manifest"] is None and bool(final), "ready" if manifest else ("n/a" if job["manifest"] is None and final else "waiting")),
        ("Uploaded", bool(final) and len(up) >= len(final), f"{len(up)}/{len(final)} private+"),
    ]


def job_state(job):
    q = job.get("queue")
    if q:
        if q.get("status") == "cancelled":
            return "cancelled"
        if pid_alive(q.get("pid")):
            return "running"
        if q.get("status") == "running":
            return "stopped"
        if q.get("status") == "queued":
            return "queued"
    st_ = stages(job)
    done = sum(1 for s in st_ if s[1])
    if done == len(st_):
        return "complete"
    if job.get("status") == "running" and done < 7:
        return "in progress"
    return "ready to upload" if st_[6][1] and not st_[7][1] else "partial"


# ---------------------------------------------------------------- thumbnails
def thumb(path):
    THUMBS.mkdir(exist_ok=True)
    out = THUMBS / f"{path.parent.parent.name}_{path.parent.name}_{path.stem}_{int(path.stat().st_mtime)}.jpg"
    if not out.exists():
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-ss", "4", "-i", str(path), "-frames:v", "1",
                        "-vf", "scale=270:-2", str(out)], capture_output=True)
    return str(out) if out.exists() else None


# ------------------------------------------------------------------ requests
def parse_url(raw):
    m = YT_ID.search(raw.strip())
    return (m.group(1), f"https://www.youtube.com/watch?v={m.group(1)}") if m else (None, None)


def add_request(raw, max_clips, upload, note):
    vid, url = parse_url(raw)
    if not vid:
        return "That doesn't look like a YouTube video link."
    known = {YT_ID.search(j["url"]).group(1) for j in all_jobs() if YT_ID.search(j["url"])}
    if vid in known:
        return f"{vid} is already in the pipeline."
    q = load(QUEUE_F, [])
    q.append({"id": f"req_{vid}", "video_id": vid, "url": url, "max_clips": int(max_clips), "upload": upload,
              "note": note.strip(), "status": "queued", "created": datetime.now().isoformat(timespec="seconds")})
    save(QUEUE_F, q)
    return None


def update_request(rid, **kw):
    q = load(QUEUE_F, [])
    for e in q:
        if e["id"] == rid:
            e.update(kw)
    save(QUEUE_F, q)


def claude_bin():
    return os.getenv("CLAUDE_BIN") or shutil.which("claude")


def start_worker(entry):
    binary = claude_bin()
    if not binary or not TEMPLATE.exists():
        return "Claude CLI or tools/worker_prompt.md not found."
    ns = f"clips/w_req_{entry['video_id']}"
    for sub in ("source", "out", "preview", "final"):
        (ROOT / ns / sub).mkdir(parents=True, exist_ok=True)
    prompt = (TEMPLATE.read_text().replace("{{", "\0L").replace("}}", "\0R")
              .format(ROOT=ROOT, URL=entry["url"], ID=entry["video_id"], NS=ns, MAX_CLIPS=entry["max_clips"])
              .replace("\0L", "{").replace("\0R", "}"))
    if entry.get("note"):
        prompt += f"\nUser note for this video: {entry['note']}\n"
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / f"{entry['id']}.log", "w")
    proc = subprocess.Popen([binary, "-p", prompt, "--allowedTools", "Bash", "Read", "Write", "Edit", "Glob", "Grep",
                             "--permission-mode", "acceptEdits"],
                            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    update_request(entry["id"], status="running", pid=proc.pid, started=datetime.now().isoformat(timespec="seconds"))
    return None


# ----------------------------------------------------------------------- UI
STATE_ICON = {"queued": "🕒", "running": "⚙️", "in progress": "⚙️", "stopped": "⏹️", "cancelled": "🚫",
              "complete": "✅", "ready to upload": "📤", "partial": "◐"}


def banner():
    info = load(UPLOADS_F, {})
    if info.get("daily_limit_hit"):
        st.warning(f"YouTube upload limit hit on {info['daily_limit_hit']}: {info.get('note', '')} "
                   "Verifying the channel is something only you can do (Studio → Verify).")


@st.fragment(run_every=5)
def overview():
    jobs = all_jobs()
    ups = load(UPLOADS_F, {}).get("uploads", [])
    ready = sum(max(0, len(final_clips(j)) - len(uploads_for(j))) for j in jobs)
    running = sum(1 for j in jobs if job_state(j) in ("running", "in progress"))
    a, b, c, d = st.columns(4)
    a.metric("Videos in pipeline", len(jobs))
    b.metric("Working now", running)
    c.metric("Clips ready, not uploaded", ready)
    d.metric("Uploaded", len(ups), help=f"{sum(1 for u in ups if u['status'] == 'Private')} private")
    banner()
    for job in jobs:
        s = stages(job)
        done = sum(1 for x in s if x[1])
        with st.container(border=True):
            h1, h2 = st.columns([4, 1])
            h1.markdown(f"**{job['name']}**  \n[{job['url']}]({job['url']}) · {job.get('license', '')}")
            h2.markdown(f"### {STATE_ICON.get(job_state(job), '•')} {job_state(job)}")
            st.progress(done / len(s), text=f"{done}/{len(s)} stages")
            cols = st.columns(len(s))
            for col, (label, ok, detail) in zip(cols, s):
                col.markdown(f"{'✅' if ok else '⬜'} **{label}**  \n<small>{detail}</small>", unsafe_allow_html=True)


def clips_tab():
    jobs = all_jobs()
    names = {j["name"]: j for j in jobs}
    job = names[st.selectbox("Video", list(names))]
    clips = final_clips(job)
    if not clips:
        st.info("No finished clips for this video yet. Raw cuts and mixes appear here as the stages finish.")
        return
    manifest = load(CLIPS / job["manifest"], []) if job.get("manifest") else []
    by_file = {Path(m["file"]).name: m for m in manifest}
    ups = uploads_for(job)
    sel = st.session_state.get("play")
    cols = st.columns(5)
    for i, p in enumerate(clips):
        m = by_file.get(p.name) or by_file.get(p.name.replace("_up", ""), {})
        with cols[i % 5]:
            t = thumb(p)
            if t:
                st.image(t)
            title = m.get("title") or (ups[i]["title"] if i < len(ups) else p.name)
            st.caption(f"**{title}**")
            if st.button("▶ Play", key=f"play_{p}"):
                st.session_state["play"] = str(p)
                st.rerun()
    if sel and Path(sel).exists() and Path(sel).parent == (CLIPS / job["final"]):
        p = Path(sel)
        m = by_file.get(p.name, {})
        left, right = st.columns([1, 2])
        left.video(str(p))
        right.markdown(f"### {m.get('title', p.name)}")
        if m:
            right.write(m.get("description", ""))
            right.write("Tags: " + ", ".join(m.get("tags", [])))
            if m.get("notes"):
                right.warning(m["notes"])


def requests_tab():
    st.subheader("Request a new video")
    with st.form("req", clear_on_submit=True):
        url = st.text_input("YouTube link", placeholder="https://www.youtube.com/watch?v=…")
        c1, c2 = st.columns(2)
        n = c1.number_input("Max clips", 1, 8, 5)
        up = c2.checkbox("Also upload as Private when ready", value=True)
        note = st.text_input("Note for the worker (optional)", placeholder="e.g. focus on the funniest fails, skip intros")
        if st.form_submit_button("Add to queue"):
            err = add_request(url, n, up, note)
            st.error(err) if err else st.success("Queued.")
    st.caption("Only link videos you have the right to use. Creative Commons (reuse allowed) is the one licence signal "
               "YouTube gives; a CC label does not clear music or clips from others inside the video.")
    q = load(QUEUE_F, [])
    if not q:
        st.info("No requests yet.")
        return
    allow = st.checkbox("I understand a headless Claude worker will run shell commands (yt-dlp, ffmpeg, python) on this machine.")
    for e in q:
        with st.container(border=True):
            job = queue_as_job(e)
            c1, c2, c3 = st.columns([4, 1, 1])
            c1.markdown(f"**{e['url']}**  \n{STATE_ICON.get(job_state(job), '')} {job_state(job)} · max {e['max_clips']} clips"
                        f"{' · upload when ready' if e['upload'] else ''}{' · ' + e['note'] if e['note'] else ''}")
            alive = pid_alive(e.get("pid"))
            if e["status"] in ("queued", "stopped", "cancelled") or (e["status"] == "running" and not alive):
                if c2.button("Start worker", key=f"s_{e['id']}", disabled=not allow):
                    err = start_worker(e)
                    st.error(err) if err else st.rerun()
            if alive and c2.button("Stop", key=f"k_{e['id']}"):
                os.killpg(os.getpgid(e["pid"]), signal.SIGTERM)
                update_request(e["id"], status="stopped")
                st.rerun()
            if not alive and c3.button("Remove", key=f"r_{e['id']}"):
                save(QUEUE_F, [x for x in q if x["id"] != e["id"]])
                st.rerun()
            log = LOGS / f"{e['id']}.log"
            if log.exists():
                with st.expander("Worker log"):
                    st.code(log.read_text()[-4000:] or "(empty so far)")


def uploads_tab():
    banner()
    info = load(UPLOADS_F, {})
    rows = [{"Video": next((j["name"] for j in all_jobs() if j["id"] == u["job"]), u["job"]), "Title": u["title"],
             "Visibility": u["status"], "Tags saved": "yes" if u["tags_saved"] else "no", "Notice": u.get("notice", "")}
            for u in info.get("uploads", [])]
    st.dataframe(rows, width="stretch", hide_index=True)
    st.subheader("Ready to upload")
    waiting = []
    for j in all_jobs():
        for p in final_clips(j)[len(uploads_for(j)):]:
            waiting.append({"Video": j["name"], "File": str(p.relative_to(ROOT))})
    st.dataframe(waiting, width="stretch", hide_index=True) if waiting else st.success("Nothing waiting.")
    st.info("To upload these as Private, tell Claude Code: \"upload the ready clips\". It uses your logged-in Chrome, "
            "never publishes, and stops at YouTube's daily limit. Making a video Public is always your call in Studio.")


st.title("🎞️ Clipping Studio")
tab1, tab2, tab3, tab4 = st.tabs(["Pipeline", "Clips", "Requests", "Uploads"])
with tab1:
    overview()
with tab2:
    clips_tab()
with tab3:
    requests_tab()
with tab4:
    uploads_tab()
