"""
Keyboard event listener for screen-share reactions.
Non-blocking keyboard control via pynput.
"""

import threading
from typing import Callable, Optional
from pynput import keyboard


class KeyboardController:
    """
    Non-blocking keyboard listener for reaction app control.
    Emits callbacks for key presses without blocking Streamlit.
    """

    def __init__(self):
        """Initialize the keyboard controller."""
        self.listener = None
        self.running = False

        # Callback handlers
        self.on_space = None
        self.on_reaction = None
        self.on_save_transcript = None
        self.on_save_screenshot = None
        self.on_quit = None
        self.on_scrub_forward = None
        self.on_scrub_backward = None
        self.on_speed_up = None
        self.on_speed_down = None

    def _on_press(self, key):
        """Handle key press event."""
        try:
            # Special keys
            if key == keyboard.Key.space:
                if self.on_space:
                    self.on_space()
            elif key == keyboard.Key.left:
                if self.on_scrub_backward:
                    self.on_scrub_backward()
            elif key == keyboard.Key.right:
                if self.on_scrub_forward:
                    self.on_scrub_forward()

            # Regular keys
            elif hasattr(key, 'char') and key.char:
                char = key.char.lower()

                if char == 'r':
                    if self.on_reaction:
                        self.on_reaction()
                elif char == 't':
                    if self.on_save_transcript:
                        self.on_save_transcript()
                elif char == 's':
                    if self.on_save_screenshot:
                        self.on_save_screenshot()
                elif char == 'q':
                    if self.on_quit:
                        self.on_quit()
                elif char == '+' or char == '=':
                    if self.on_speed_up:
                        self.on_speed_up()
                elif char == '-':
                    if self.on_speed_down:
                        self.on_speed_down()

        except AttributeError:
            pass  # Handle special keys without char attribute

    def _on_release(self, key):
        """Handle key release event (used for quit)."""
        try:
            if key == keyboard.Key.esc:
                # ESC key to stop listener
                return False
        except AttributeError:
            pass

    def start(self):
        """Start listening for keyboard events (non-blocking)."""
        if self.running:
            return

        self.running = True
        self.listener = keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release
        )
        self.listener.start()

    def stop(self):
        """Stop listening for keyboard events."""
        if self.listener:
            self.listener.stop()
            self.running = False

    def set_callbacks(
        self,
        on_space: Optional[Callable] = None,
        on_reaction: Optional[Callable] = None,
        on_save_transcript: Optional[Callable] = None,
        on_save_screenshot: Optional[Callable] = None,
        on_quit: Optional[Callable] = None,
        on_scrub_forward: Optional[Callable] = None,
        on_scrub_backward: Optional[Callable] = None,
        on_speed_up: Optional[Callable] = None,
        on_speed_down: Optional[Callable] = None,
    ):
        """
        Set callback functions for keyboard events.

        Args:
            on_space: Called when SPACE is pressed
            on_reaction: Called when R is pressed
            on_save_transcript: Called when T is pressed
            on_save_screenshot: Called when S is pressed
            on_quit: Called when Q is pressed
            on_scrub_forward: Called when RIGHT arrow is pressed
            on_scrub_backward: Called when LEFT arrow is pressed
            on_speed_up: Called when + is pressed
            on_speed_down: Called when - is pressed
        """
        if on_space:
            self.on_space = on_space
        if on_reaction:
            self.on_reaction = on_reaction
        if on_save_transcript:
            self.on_save_transcript = on_save_transcript
        if on_save_screenshot:
            self.on_save_screenshot = on_save_screenshot
        if on_quit:
            self.on_quit = on_quit
        if on_scrub_forward:
            self.on_scrub_forward = on_scrub_forward
        if on_scrub_backward:
            self.on_scrub_backward = on_scrub_backward
        if on_speed_up:
            self.on_speed_up = on_speed_up
        if on_speed_down:
            self.on_speed_down = on_speed_down
