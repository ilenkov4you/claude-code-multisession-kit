#!/usr/bin/env python3
"""Keeps the browser from opening a video page without a step that mutes it.

Why. A session that opens a video page only to read a number (views, length) and then ends its turn
leaves a tab that may start playing with sound - sometimes a long talk, and autoplay can move on to the
next video. Numbers of a YouTube video are available without a browser anyway: the page fetched with
curl contains "viewCount", "likeCount" and "lengthSeconds".

Fires before navigation in the built-in browser of the Claude desktop app and in Claude in Chrome
(navigate, browser_batch, preview_start) to YouTube, Vimeo, VK Video, Rutube, Kinescope, TED, Dzen video,
TikTok, Spotify, Apple Podcasts, Threads (video in the feed), Podster and Yandex Music (podcast players).
It lets through only a browser_batch where the navigation is immediately followed by a javascript_tool
step that mutes and pauses media (its text contains "muted" and "pause("). Otherwise it blocks the call
(exit code 2) and tells Claude how to do it.
"""
import json
import re
import sys
from urllib.parse import urlparse

VIDEO_HOSTS = re.compile(
    r"(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com|vimeo\.com|vkvideo\.ru|rutube\.ru"
    r"|kinescope\.io|tiktok\.com|open\.spotify\.com|creators\.spotify\.com|podcasts\.apple\.com"
    r"|threads\.com|threads\.net|podster\.fm|music\.yandex\.ru|music\.yandex\.com)$"
)
VIDEO_PATHS = {  # site: path prefixes with video
    "vk.com": ("/video", "/clip"),
    "vk.ru": ("/video", "/clip"),
    "ted.com": ("/talks",),
    "dzen.ru": ("/video", "/shorts"),
}

SNIPPET = (
    "document.addEventListener('play',e=>{e.target.muted=true;e.target.pause()},true);"
    "document.querySelectorAll('video,audio').forEach(m=>{m.muted=true;m.pause()})"
)


def is_video(url):
    if not isinstance(url, str) or not url or url in ("back", "forward"):
        return False
    try:
        u = urlparse(url if "://" in url else "https://" + url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if VIDEO_HOSTS.search(host):
        return True
    for site, prefixes in VIDEO_PATHS.items():
        if (host == site or host.endswith("." + site)) and u.path.startswith(prefixes):
            return True
    return False


def mutes(action):
    if not isinstance(action, dict) or not str(action.get("name", "")).endswith("javascript_tool"):
        return False
    text = (action.get("input") or {}).get("text", "")
    return "muted" in text and "pause(" in text


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    bad = []
    if tool.endswith("browser_batch"):
        actions = inp.get("actions") or []
        for i, a in enumerate(actions):
            if isinstance(a, dict) and str(a.get("name", "")).endswith("navigate"):
                url = (a.get("input") or {}).get("url", "")
                nxt = actions[i + 1] if i + 1 < len(actions) else None
                if is_video(url) and not mutes(nxt):
                    bad.append(url)
    elif is_video(inp.get("url")):
        bad.append(inp["url"])
    if not bad:
        return 0
    print(
        f"no-video-sound hook: a page with video ({bad[0]}) may start playing with sound. "
        "Take YouTube video numbers without a browser: curl the video page, it contains \"viewCount\", \"likeCount\" "
        "and \"lengthSeconds\". If you really need the page, open it with browser_batch where navigate is "
        "immediately followed, with no waits, by javascript_tool with this text:\n"
        f"{SNIPPET}\n"
        "When you are done with the page, close the tab (tabs_close).",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
