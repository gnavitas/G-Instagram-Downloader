"""Entry point for G+ Instagram Downloader."""

from __future__ import annotations

import sys


def _prepare_worker_streams() -> None:
    """Restore redirected standard streams in windowed Windows builds."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    import msvcrt
    import os

    get_handle = ctypes.windll.kernel32.GetStdHandle
    get_handle.argtypes = [wintypes.DWORD]
    get_handle.restype = wintypes.HANDLE
    for name, handle_id, mode in (("stdin", -10, "r"), ("stdout", -11, "w"), ("stderr", -12, "w")):
        if getattr(sys, name) is None:
            handle = get_handle(handle_id)
            if handle and handle != ctypes.c_void_p(-1).value:
                fd = msvcrt.open_osfhandle(handle, os.O_RDONLY if mode == "r" else 0)
                setattr(sys, name, os.fdopen(fd, mode, encoding="utf-8", errors="replace", buffering=1))


def _run_instaloader_worker(argv: list[str]) -> int:
    """Execute instaloader CLI in-process when invoked by the frozen executable."""
    try:
        import browser_cookie3  # noqa: F401
    except Exception:
        sys.modules["browser_cookie3"] = None  # type: ignore[assignment]

    from app.highlights import install_highlight_support
    install_highlight_support()
    argv = argv.copy()
    if "--gplus-organize" in argv:
        argv.remove("--gplus-organize")
        custom_filename = ""
        if "--filename-pattern" in argv:
            index = argv.index("--filename-pattern")
            if index + 1 < len(argv):
                custom_filename = argv[index + 1]
        from app.organization import install_media_organization
        install_media_organization(custom_filename)

    if "--gplus-skip-covers" in argv:
        argv.remove("--gplus-skip-covers")
        from instaloader import Instaloader
        Instaloader.download_highlight_cover = lambda self, highlight, target: None
    if "--gplus-reel-limit" in argv:
        index = argv.index("--gplus-reel-limit")
        limit = int(argv[index + 1])
        del argv[index:index + 2]
        from app.organization import install_reel_limit
        install_reel_limit(limit)

    import instaloader.__main__ as instaloader_main

    sys.argv = ["instaloader", *argv]
    try:
        instaloader_main.main()
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    return 0


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("--instaloader-worker", "--preview-worker", "--saved-worker", "--story-tray-worker"):
        _prepare_worker_streams()
    if len(sys.argv) > 1 and sys.argv[1] == "--story-tray-worker":
        from app.story_tray import run_story_tray_worker
        raise SystemExit(run_story_tray_worker())
    if len(sys.argv) > 1 and sys.argv[1] == "--saved-worker":
        from app.saved import run_saved_worker
        raise SystemExit(run_saved_worker())
    if len(sys.argv) > 1 and sys.argv[1] == "--preview-worker":
        from app.preview import run_preview_worker
        raise SystemExit(run_preview_worker())
    if len(sys.argv) > 1 and sys.argv[1] == "--instaloader-worker":
        raise SystemExit(_run_instaloader_worker(sys.argv[2:]))

    from app.ui import InstaloaderApp

    app = InstaloaderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
