"""
Video frame extraction and processing utilities.
Handles extracting frames from video files and URLs.
"""

import io
import base64
from pathlib import Path
from PIL import Image
import cv2


def extract_frame_from_file(video_path: str, timestamp_sec: float = None) -> tuple:
    """
    Extract a frame from a video file.

    Args:
        video_path: Path to the video file
        timestamp_sec: Seconds into the video to extract frame from (None = current frame or first frame)

    Returns:
        Tuple of (PIL.Image, base64_string)
    """
    try:
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Cannot open video file: {video_path}")

        # Get FPS to calculate frame number
        fps = cap.get(cv2.CAP_PROP_FPS)
        if timestamp_sec is not None:
            frame_num = int(timestamp_sec * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)

        ret, frame = cap.read()
        cap.release()

        if not ret:
            raise ValueError("Could not read frame from video")

        # Convert BGR to RGB for PIL
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(frame_rgb)

        # Convert to base64
        buffered = io.BytesIO()
        pil_image.save(buffered, format="JPEG")
        b64_string = base64.b64encode(buffered.getvalue()).decode()

        return pil_image, b64_string

    except Exception as e:
        raise RuntimeError(f"Error extracting frame: {str(e)}")


def get_video_duration(video_path: str) -> float:
    """
    Get the duration of a video file in seconds.

    Args:
        video_path: Path to the video file

    Returns:
        Duration in seconds
    """
    try:
        cap = cv2.VideoCapture(video_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()

        if fps == 0:
            return 0
        return total_frames / fps
    except Exception as e:
        raise RuntimeError(f"Error getting video duration: {str(e)}")


def save_frame_screenshot(pil_image: Image, output_dir: str = "./clips/screenshots") -> str:
    """
    Save a frame as a screenshot.

    Args:
        pil_image: PIL Image object
        output_dir: Directory to save to

    Returns:
        Path to saved screenshot
    """
    try:
        Path(output_dir).mkdir(parents=True, exist_ok=True)

        # Generate timestamp-based filename
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"screenshot_{timestamp}.jpg"
        filepath = Path(output_dir) / filename

        pil_image.save(filepath, format="JPEG")
        return str(filepath)

    except Exception as e:
        raise RuntimeError(f"Error saving screenshot: {str(e)}")
