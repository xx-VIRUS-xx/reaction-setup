"""
Claude Screen-Share Reaction Setup - Phase 1 MVP
Streamlit app for uploading videos and generating Claude reactions via keyboard control.
"""

import os
import base64
from pathlib import Path
from datetime import datetime
import streamlit as st
from dotenv import load_dotenv

from claude_reactions import ClaudeReactionEngine
from video_processor import extract_frame_from_file, get_video_duration, save_frame_screenshot
from keyboard_controller import KeyboardController


# Load environment variables
load_dotenv()

# Configure Streamlit
st.set_page_config(
    page_title="Claude Screen-Share Reactions",
    page_icon="🎬",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize session state
if "reaction_engine" not in st.session_state:
    from claude_reactions import check_claude_cli
    cli_error = check_claude_cli()
    if cli_error:
        st.error(cli_error)
        st.stop()
    st.session_state.reaction_engine = ClaudeReactionEngine()

if "keyboard_controller" not in st.session_state:
    st.session_state.keyboard_controller = KeyboardController()

if "current_frame" not in st.session_state:
    st.session_state.current_frame = None

if "current_frame_b64" not in st.session_state:
    st.session_state.current_frame_b64 = None

if "reactions" not in st.session_state:
    st.session_state.reactions = []

if "is_playing" not in st.session_state:
    st.session_state.is_playing = False

if "current_timestamp" not in st.session_state:
    st.session_state.current_timestamp = 0.0

if "reaction_style" not in st.session_state:
    st.session_state.reaction_style = "cynical"

if "show_info" not in st.session_state:
    st.session_state.show_info = False

if "last_reaction" not in st.session_state:
    st.session_state.last_reaction = ""


# Header
st.title("🎬 Claude Screen-Share Reactions")
st.markdown("Upload a video and press **R** to get real-time Claude reactions. Control playback with keyboard shortcuts.")

# Sidebar for settings
with st.sidebar:
    st.header("⚙️ Settings")

    # Reaction style selector
    st.session_state.reaction_style = st.selectbox(
        "Reaction Style",
        options=st.session_state.reaction_engine.get_available_styles(),
        index=0,
        help="Choose Claude's personality for reactions"
    )

    # Keyboard shortcuts legend
    with st.expander("⌨️ Keyboard Shortcuts", expanded=st.session_state.show_info):
        st.markdown("""
        | Key | Action |
        |-----|--------|
        | **SPACE** | Play/Pause |
        | **R** | Trigger Reaction |
        | **S** | Save Screenshot |
        | **T** | Export Transcript |
        | **← / →** | Scrub (±5 sec) |
        | **+ / −** | Speed (±0.25x) |
        | **Q** | Quit |
        """)

    st.divider()

    # Show reaction context
    if st.session_state.reactions:
        st.subheader("📝 Reactions So Far")
        for i, reaction in enumerate(st.session_state.reactions[-3:], 1):
            st.caption(f"**{i}.** {reaction}")


# Main content area
col1, col2 = st.columns([2, 1])

with col1:
    st.subheader("📹 Video Input")

    # Video upload
    uploaded_file = st.file_uploader(
        "Upload a video file",
        type=["mp4", "avi", "mov", "mkv", "webm"],
        help="Supported formats: MP4, AVI, MOV, MKV, WebM"
    )

    if uploaded_file:
        # Save uploaded file temporarily
        temp_video_path = f"/tmp/{uploaded_file.name}"
        with open(temp_video_path, "wb") as f:
            f.write(uploaded_file.getbuffer())

        # Get video info
        try:
            duration = get_video_duration(temp_video_path)
            st.success(f"✅ Video loaded: {uploaded_file.name} ({duration:.1f}s)")

            # Store video path in session
            st.session_state.video_path = temp_video_path
            st.session_state.video_duration = duration

            # Current timestamp slider
            st.session_state.current_timestamp = st.slider(
                "Video Position",
                min_value=0.0,
                max_value=duration,
                value=st.session_state.current_timestamp,
                step=0.1,
                format="%.1f s"
            )

            # Extract and display current frame
            try:
                frame, frame_b64 = extract_frame_from_file(
                    temp_video_path,
                    timestamp_sec=st.session_state.current_timestamp
                )
                st.session_state.current_frame = frame
                st.session_state.current_frame_b64 = frame_b64

                st.image(frame, use_column_width=True, caption=f"Frame @ {st.session_state.current_timestamp:.1f}s")

            except Exception as e:
                st.error(f"Error extracting frame: {str(e)}")

            st.divider()

            # Control buttons
            col_play, col_react, col_shot = st.columns(3)

            with col_play:
                if st.button("▶️ Play/Pause", use_container_width=True):
                    st.session_state.is_playing = not st.session_state.is_playing
                    st.rerun()

            with col_react:
                if st.button("💬 React (R)", use_container_width=True, type="primary"):
                    st.session_state.show_info = False
                    if st.session_state.current_frame_b64:
                        with st.spinner("Claude is reacting..."):
                            try:
                                reaction = st.session_state.reaction_engine.get_reaction(
                                    frame_b64=st.session_state.current_frame_b64,
                                    context_so_far=st.session_state.reaction_engine.get_conversation_context(),
                                    prompt_template=st.session_state.reaction_style
                                )
                                st.session_state.reactions.append(reaction)
                                st.session_state.last_reaction = reaction
                                st.rerun()
                            except Exception as e:
                                st.error(f"Error getting reaction: {str(e)}")
                    else:
                        st.error("No frame available")

            with col_shot:
                if st.button("📸 Screenshot (S)", use_container_width=True):
                    if st.session_state.current_frame:
                        try:
                            screenshot_path = save_frame_screenshot(st.session_state.current_frame)
                            st.success(f"Screenshot saved to {screenshot_path}")
                        except Exception as e:
                            st.error(f"Error saving screenshot: {str(e)}")

        except Exception as e:
            st.error(f"Error loading video: {str(e)}")

    else:
        st.info("👆 Upload a video file to get started")


with col2:
    st.subheader("💬 Reactions")

    if st.session_state.reactions:
        reactions_container = st.container(border=True)
        with reactions_container:
            for i, reaction in enumerate(st.session_state.reactions, 1):
                st.markdown(f"**{i}.** {reaction}")
                st.caption(f"Style: {st.session_state.reaction_style}")
                st.divider()

    else:
        st.info("No reactions yet. Press R to trigger one!")

    # Export transcript button
    if st.session_state.reactions:
        st.divider()
        transcript = "\n".join([f"{i}. {r}" for i, r in enumerate(st.session_state.reactions, 1)])

        if st.button("💾 Save Transcript (T)", use_container_width=True):
            output_dir = Path("./clips")
            output_dir.mkdir(exist_ok=True)

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            transcript_path = output_dir / f"reactions_{timestamp}.txt"

            with open(transcript_path, "w") as f:
                f.write(f"Claude Reactions Transcript\n")
                f.write(f"Style: {st.session_state.reaction_style}\n")
                f.write(f"Generated: {datetime.now().isoformat()}\n")
                f.write(f"{'='*50}\n\n")
                f.write(transcript)

            st.success(f"✅ Transcript saved to {transcript_path}")

        # Reset button
        if st.button("🔄 Clear Reactions", use_container_width=True):
            st.session_state.reactions = []
            st.session_state.reaction_engine.reset_conversation()
            st.rerun()


# Footer
st.divider()
st.markdown("""
---
**How to use:**
1. Upload a video file
2. Click "React" or press **R** to trigger Claude's reaction to the current frame
3. Use the slider to scrub through the video
4. Save a transcript with **T** or a screenshot with **S**
5. Press **Q** to quit (or close the app)

**Tips:**
- Claude reacts to what's on screen, so pause at interesting moments before hitting R
- Different reaction styles for different content types (code, crypto, general tech)
- Reactions are context-aware: Claude remembers previous reactions for continuity
""")
