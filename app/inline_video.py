"""Stream a video into a Windows window using the installed VLC runtime."""

import os
import sys
from pathlib import Path
from urllib.parse import urlparse

_dll_handles = []


def load_vlc():
    if sys.platform != "win32":
        raise RuntimeError("Inline playback currently requires Windows.")
    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "VideoLAN" / "VLC",
             Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "VideoLAN" / "VLC"]
    dll_dir = next((root for root in roots if (root / "libvlc.dll").is_file()), None)
    if dll_dir is None:
        raise RuntimeError("Install VLC for Windows to enable inline playback.")
    if hasattr(os, "add_dll_directory"):
        _dll_handles.append(os.add_dll_directory(str(dll_dir)))
    os.environ["PYTHON_VLC_LIB_PATH"] = str(dll_dir / "libvlc.dll")
    os.environ["PYTHON_VLC_MODULE_PATH"] = str(dll_dir / "plugins")
    try:
        import vlc
        return vlc
    except (ImportError, OSError, SystemExit) as exc:
        raise RuntimeError("Could not load VLC. Check that VLC matches the app's architecture.") from exc


class StreamPlayer:
    def __init__(self, hwnd):
        self.vlc = load_vlc()
        self.instance = self.vlc.Instance("--no-video-title-show", "--network-caching=350", "--quiet")
        if not self.instance:
            raise RuntimeError("Could not start the VLC playback engine.")
        self.player = self.instance.media_player_new()
        self.player.set_hwnd(hwnd)
        self.media = None

    def play(self, url):
        if urlparse(url).scheme != "https":
            raise ValueError("A secure video stream is unavailable.")
        self.stop()
        self.media = self.instance.media_new_location(url)
        self.media.add_option(":http-referrer=https://www.instagram.com/")
        self.player.set_media(self.media)
        if self.player.play() == -1:
            raise RuntimeError("Could not start the video stream.")

    def pause(self):
        self.player.set_pause(1)

    def resume(self):
        self.player.set_pause(0)

    def state(self):
        state = self.player.get_state()
        if state == self.vlc.State.Error:
            return "error"
        if state == self.vlc.State.Ended:
            return "ended"
        if state == self.vlc.State.Paused:
            return "paused"
        if state == self.vlc.State.Playing:
            return "playing"
        return "loading"

    def stop(self):
        self.player.stop()
        if self.media is not None:
            self.media.release()
            self.media = None

    def close(self):
        self.stop()
        self.player.release()
        self.instance.release()
