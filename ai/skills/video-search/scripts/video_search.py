#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Search YouTube and Bilibili and print JSON for an agent to compare.

YouTube goes through yt-dlp. Bilibili goes through its unofficial web API,
because yt-dlp's fast Bilibili search returns links without titles or counts.
Every command prints {"results": [...], "errors": [...]}. Exit status: 0 if any
request completed, 1 if all failed, 2 for invalid arguments, which print a usage
message on stderr instead of JSON.
"""

import argparse
import html
import http.client
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

YOUTUBE_WORKERS = 4
YTDLP_TIMEOUT = 90
HTTP_TIMEOUT = 20
BILI_PAUSE = 0.5
PARTS_PER_CALL = 12
CONFIG = Path.home() / ".config/video-search/config.json"
DESCRIPTION_LIMIT = 1500
PARTS_LIMIT = 200
WEAK_VIEWS = 1000
RECENT_DAYS = 90
BROWSERS = {"brave", "chrome", "chromium", "edge", "firefox", "opera",
            "safari", "vivaldi", "whale"}
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/140.0.0.0 Safari/537.36")
BILI_HOME = "https://www.bilibili.com/"
BILI_API = "https://api.bilibili.com/x/"


class VideoError(Exception):
    """A request failed in a way the caller should report."""


class Blocked(Exception):
    """Bilibili answered 412."""


# --- URLs ---

def parse_url(url):
    """Return (site, video id, part or None), or raise ValueError."""
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    query = urllib.parse.parse_qs(parsed.query)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"not an http(s) URL: {url}")
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com",
                "music.youtube.com", "youtu.be"):
        if host == "youtu.be":
            video = parsed.path.strip("/")
        elif parsed.path.rstrip("/") == "/watch":
            video = query.get("v", [""])[0]
        else:
            found = re.fullmatch(r"/(?:shorts|live|embed)/([^/]+)/?", parsed.path)
            video = found[1] if found else ""
        if re.fullmatch(r"[0-9A-Za-z_-]{11}", video):
            return "youtube", video, None
    elif host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com"):
        found = re.fullmatch(r"/video/(BV[0-9A-Za-z]{10}|av[0-9]+)/?", parsed.path)
        if found:
            part = query.get("p", [""])[0]
            valid = part.isascii() and part.isdigit() and int(part) > 0
            return "bilibili", found[1], int(part) if valid else None
    raise ValueError(f"not a YouTube or Bilibili video URL: {url}")


def video_url(site, video):
    if site == "youtube":
        return f"https://www.youtube.com/watch?v={video}"
    return f"https://www.bilibili.com/video/{video}"


# --- Shared result fields ---

def clean_html(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def parse_duration(text):
    """Seconds from "293:4" or "1:02:03"; None when absent."""
    try:
        total = 0
        for field in str(text).split(":"):
            total = total * 60 + int(field)
        return total
    except ValueError:
        return None


def truncate(text, limit):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + " [truncated]"


def iso_date(timestamp):
    return time.strftime("%Y-%m-%d", time.gmtime(timestamp)) if timestamp else None


def engagement(views, uploaded, now=None, **counts):
    """Per-view ratios and age, which only rank videos within one site."""
    out = {}
    if views:
        for name, count in counts.items():
            if count is not None:
                out[f"{name}_per_view"] = round(count / views, 5)
        out["weak_evidence"] = views < WEAK_VIEWS
    if uploaded:
        days = max(((now or time.time()) - uploaded) / 86400, 1)
        out["age_days"] = int(days)
        out["recent"] = days < RECENT_DAYS
        if views is not None:
            out["views_per_day"] = round(views / days, 1)
    return out


# --- YouTube ---

def run_ytdlp(args, cwd=None, timeout=YTDLP_TIMEOUT):
    """Run yt-dlp without the user's config and return its stdout."""
    command = ["yt-dlp", "--no-config", "--js-runtimes", "node",
               "--skip-download", "--no-playlist", "--no-progress",
               "--ignore-no-formats-error", "--socket-timeout",
               str(HTTP_TIMEOUT), *args]
    try:
        done = subprocess.run(command, check=False, cwd=cwd,
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=timeout)
    except FileNotFoundError:
        raise VideoError("yt-dlp is not installed; run install.sh from the "
                         "dotfiles repo") from None
    except OSError as error:
        raise VideoError(f"cannot run yt-dlp: {error}") from None
    except subprocess.TimeoutExpired:
        raise VideoError(f"yt-dlp timed out after {timeout} s") from None
    if done.returncode != 0:
        lines = [line for line in done.stderr.splitlines()
                 if line.startswith("ERROR:")]
        raise VideoError(lines[-1] if lines else
                         f"yt-dlp exited with status {done.returncode}")
    return done.stdout


def ytdlp_json(args):
    try:
        data = json.loads(run_ytdlp(["--dump-single-json", *args]))
    except json.JSONDecodeError:
        raise VideoError("yt-dlp returned invalid JSON") from None
    if not isinstance(data, dict):
        raise VideoError("yt-dlp returned no video data")
    return data


def youtube_search(query, limit):
    data = ytdlp_json(["--flat-playlist", "--", f"ytsearch{limit}:{query}"])
    results = []
    for entry in data.get("entries") or []:
        if not entry or entry.get("ie_key") != "Youtube":
            continue
        video = entry["id"]
        results.append({
            "site": "youtube", "id": video, "url": video_url("youtube", video),
            "title": entry.get("title"), "author": entry.get("channel"),
            "duration_s": entry.get("duration"), "views": entry.get("view_count"),
            "description": truncate(entry.get("description"), 300),
        })
    return results


def youtube_info(video, *options):
    info = ytdlp_json([*options, "--", video_url("youtube", video)])
    # --ignore-no-formats-error turns a missing video into a nearly empty result.
    if not info.get("channel") and info.get("view_count") is None:
        raise VideoError("video is unavailable, private, or does not exist")
    return info


def track_name(track):
    """The language code without the markers for automatic captions."""
    return track.removesuffix("-orig").removeprefix("ai-").lower()


def match_language(manual, automatic, wanted):
    """The track for `wanted`, or None if none matches or several do.

    An exact match wins, and human captions come before automatic ones. Another
    region of the same language is used only when it is the sole candidate.
    """
    if wanted in manual or wanted in automatic:
        return wanted
    name = track_name(wanted)
    if "-" in name:
        for track in [*manual, *automatic]:
            if track_name(track) == name:
                return track
    for group in (manual, automatic):
        close = [t for t in group if same_language(track_name(t), name)]
        exact = [t for t in close if track_name(t) == name]
        if exact or close:
            return exact[0] if exact else close[0] if len(close) == 1 else None
    return None


def original_track(info):
    """The automatic captions of the original audio, or None if unclear.

    AI-dubbed videos have one "-orig" track per dub, so match the declared
    language and never guess between several.
    """
    automatic = info.get("automatic_captions") or {}
    language = info.get("language")
    tracks = [k for k in automatic if k.endswith("-orig")]
    if len(tracks) == 1:
        return tracks[0]
    if language and tracks:
        return match_language([], tracks, language)
    if language:
        return next((k for k in (language, language.split("-")[0])
                     if k in automatic), None)
    return None


def original_language(info):
    track = original_track(info)
    return track.removesuffix("-orig") if track else info.get("language")


def youtube_uploaded(info):
    if info.get("timestamp"):
        return info["timestamp"]
    try:
        day = time.strptime(info.get("upload_date") or "", "%Y%m%d")
    except ValueError:
        return None
    return time.mktime(day)


def youtube_details(video):
    info = youtube_info(video)
    views, likes = info.get("view_count"), info.get("like_count")
    uploaded = youtube_uploaded(info)
    day = info.get("upload_date")
    manual = [k for k in info.get("subtitles") or {} if k != "live_chat"]
    return {
        "site": "youtube", "id": video, "url": video_url("youtube", video),
        "title": info.get("title"), "author": info.get("channel"),
        "followers": info.get("channel_follower_count"),
        "date": f"{day[:4]}-{day[4:6]}-{day[6:]}" if day else None,
        "duration_s": info.get("duration"), "views": views, "likes": likes,
        "comments": info.get("comment_count"),
        "engagement": engagement(views, uploaded, likes=likes),
        "language": original_language(info),
        "human_captions": sorted(manual)[:20],
        "automatic_captions": bool(info.get("automatic_captions")),
        "chapters": [{"start_s": c.get("start_time"), "title": c.get("title")}
                     for c in (info.get("chapters") or [])[:PARTS_LIMIT]],
        "description": truncate(info.get("description"), DESCRIPTION_LIMIT),
    }


def youtube_comments(video, limit):
    info = youtube_info(
        video, "--write-comments", "--extractor-args",
        f"youtube:max_comments={limit},{limit},0;comment_sort=top")
    return [{"likes": c.get("like_count"), "text": truncate(c.get("text"), 600)}
            for c in (info.get("comments") or [])[:limit]]


def same_language(track, wanted):
    return track.split("-")[0].lower() == wanted.split("-")[0].lower()


def choose_caption(info, wanted=None):
    """Return (track, is_automatic), or raise if nothing suits.

    Human captions win. Machine-translated tracks are never chosen: YouTube
    offers one for every language, so only the original automatic track counts.
    """
    manual = [k for k in info.get("subtitles") or {} if k != "live_chat"]
    original = original_language(info)
    spoken = original_track(info)
    unclear = [] if spoken else [
        k for k in info.get("automatic_captions") or {} if k.endswith("-orig")]
    if wanted:
        track = match_language(manual, [spoken] if spoken else unclear, wanted)
        if track:
            return track, track not in manual
    else:
        if original in manual:
            return original, False
        for language in (original, "en", "zh"):
            for track in manual:
                if language and same_language(track, language):
                    return track, False
        if spoken:
            return spoken, True
        if manual:
            return manual[0], False
    have = manual + [f"{track} (automatic)"
                     for track in ([spoken] if spoken else unclear)]
    raise VideoError(f"no {wanted or 'usable'} captions, or several that match; "
                     "available: "
                     f"{', '.join(have) or 'none'}")


def parse_json3(text):
    lines = []
    for event in json.loads(text).get("events") or []:
        # Rolling automatic captions repeat a line break as its own event.
        words = "".join(s.get("utf8", "") for s in event.get("segs") or [])
        words = " ".join(words.split())
        if words:
            lines.append((event.get("tStartMs", 0) / 1000, words))
    return lines


def youtube_transcript(video, wanted):
    info = youtube_info(video)
    if not info.get("subtitles") and not info.get("automatic_captions"):
        # YouTube sometimes leaves the captions out of one answer.
        info = youtube_info(video)
    track, automatic = choose_caption(info, wanted)
    with tempfile.TemporaryDirectory() as folder:
        # Reuse this answer: YouTube may omit the track if asked again.
        saved = Path(folder, "info.json")
        saved.write_text(json.dumps(info), encoding="utf-8")
        run_ytdlp(["--write-auto-subs" if automatic else "--write-subs",
                   "--sub-langs", f"^{re.escape(track)}$", "--sub-format", "json3",
                   "--output", "caption.%(ext)s",
                   "--load-info-json", str(saved)], cwd=folder)
        files = list(Path(folder).glob("*.json3"))
        if not files:
            raise VideoError(f"yt-dlp did not return the {track} captions")
        lines = parse_json3(files[0].read_text(encoding="utf-8"))
    return caption_result(track, automatic, lines)


# --- Bilibili ---

class Bilibili:
    """Anonymous client for the web API, one request at a time."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.ready = False
        self.refreshed = False
        self.blocked = False
        self.last = 0.0

    def fetch(self, url):
        wait = self.last + BILI_PAUSE - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Referer": BILI_HOME})
        try:
            with self.opener.open(request, timeout=HTTP_TIMEOUT) as response:
                return response.read()
        finally:
            self.last = time.monotonic()

    def attempt(self, url):
        """Return decoded JSON, fetching the home page's cookies if needed."""
        try:
            if not self.ready:
                # The API answers 412 without the cookies that this page sets.
                self.jar.clear()
                self.fetch(BILI_HOME)
                self.ready = True
            data = json.loads(self.fetch(url))
        except urllib.error.HTTPError as error:
            if error.code == 412:
                raise Blocked from None
            raise VideoError(f"Bilibili returned HTTP {error.code}") from None
        except (OSError, http.client.HTTPException) as error:
            raise VideoError(f"Bilibili request failed: {error}") from None
        except ValueError:
            raise VideoError("Bilibili returned invalid JSON") from None
        if not isinstance(data, dict):
            raise VideoError("Bilibili returned an unexpected response")
        if data.get("code") == -412:
            raise Blocked
        return data

    def get(self, url):
        """Like attempt(), but refresh cookies on the first 412 of the run.

        After a second 412, every later request fails without being sent.
        """
        while not self.blocked:
            try:
                return self.attempt(url)
            except Blocked:
                self.blocked = self.refreshed
                self.refreshed = True
                self.ready = False
        raise VideoError("Bilibili is blocking requests (HTTP 412)")

    def api(self, path, **params):
        data = self.get(f"{BILI_API}{path}?{urllib.parse.urlencode(params)}")
        if data.get("code") != 0:
            raise VideoError(f"Bilibili error {data.get('code')}: "
                             f"{data.get('message')}")
        return data.get("data") or {}

    def search(self, query, limit):
        data = self.api("web-interface/search/type", search_type="video",
                        keyword=query, page=1, page_size=min(max(limit, 20), 50))
        if "v_voucher" in data and "result" not in data:
            raise VideoError("Bilibili asked for a captcha instead of results")
        results = []
        for item in data.get("result") or []:
            # Paid courses appear as type "ketang" without a video ID.
            if item.get("type") != "video" or not item.get("bvid") or item.get("is_pay"):
                continue
            views, uploaded = item.get("play"), item.get("pubdate")
            likes, favorites = item.get("like"), item.get("favorites")
            results.append({
                "site": "bilibili", "id": item["bvid"],
                "url": video_url("bilibili", item["bvid"]),
                "title": clean_html(item.get("title")),
                "author": item.get("author"), "date": iso_date(uploaded),
                "duration_s": parse_duration(item.get("duration")),
                "views": views, "likes": likes, "favorites": favorites,
                "comments": item.get("review"),
                "engagement": engagement(views, uploaded, likes=likes,
                                         favorites=favorites),
                "members_only": bool(item.get("is_charge_video")),
                "tags": item.get("tag"),
                "description": truncate(item.get("description"), 300),
            })
        return results[:limit]

    def view(self, video):
        key = {"aid": video[2:]} if video.startswith("av") else {"bvid": video}
        info = self.api("web-interface/view", **key)
        if not info.get("bvid") or not info.get("aid"):
            raise VideoError("Bilibili returned no data for this video")
        return info

    def details(self, video):
        info = self.view(video)
        stat, owner = info.get("stat") or {}, info.get("owner") or {}
        views, uploaded = stat.get("view"), info.get("pubdate")
        pages = info.get("pages") or []
        season = info.get("ugc_season")
        result = {
            "site": "bilibili", "id": info.get("bvid"),
            "url": video_url("bilibili", info.get("bvid")),
            "title": info.get("title"), "author": owner.get("name"),
            "date": iso_date(uploaded), "duration_s": info.get("duration"),
            "claims_original": info.get("copyright") == 1,
            "members_only": bool(info.get("is_upower_exclusive")),
            "views": views, "likes": stat.get("like"),
            "favorites": stat.get("favorite"), "coins": stat.get("coin"),
            "shares": stat.get("share"), "comments": stat.get("reply"),
            "engagement": engagement(views, uploaded, likes=stat.get("like"),
                                     favorites=stat.get("favorite"),
                                     coins=stat.get("coin")),
            "part_count": len(pages),
            "parts": [{"part": p.get("page"), "title": p.get("part"),
                       "duration_s": p.get("duration")}
                      for p in pages[:PARTS_LIMIT]],
            "collection": {"title": season.get("title"),
                           "episodes": season.get("ep_count")} if season else None,
            "description": truncate(info.get("desc"), DESCRIPTION_LIMIT),
        }
        try:
            result["followers"] = self.api(
                "relation/stat", vmid=owner.get("mid")).get("follower")
        except VideoError as error:
            result["followers"] = None
            result["followers_error"] = str(error)
        return result

    def comments(self, video, limit):
        data = self.api("v2/reply", type=1, sort=1, ps=limit,
                        oid=self.view(video)["aid"])
        return [{"likes": c.get("like"),
                 "text": truncate((c.get("content") or {}).get("message"), 600)}
                for c in (data.get("replies") or [])[:limit]]

    def transcripts(self, video, parts, wanted):
        """Return (part, result or None, error or None) for each part."""
        info = self.view(video)
        cids = {p.get("page"): p.get("cid") for p in info.get("pages") or []}

        def fetch(part):
            if part not in cids:
                raise VideoError(f"part {part} does not exist")
            return self.transcript(info["aid"], cids[part], wanted)
        return [(part, *attempt(lambda p=part: fetch(p))) for part in parts]

    def transcript(self, aid, cid, wanted):
        player = self.api("player/v2", aid=aid, cid=cid)
        tracks = {t["lan"]: t["subtitle_url"]
                  for t in (player.get("subtitle") or {}).get("subtitles") or []
                  if t.get("lan") and t.get("subtitle_url")}
        if not tracks:
            if player.get("need_login_subtitle"):
                raise VideoError("login required: Bilibili hides this video's "
                                 "subtitles from anonymous users")
            raise VideoError("this video has no subtitles")
        track = choose_bilibili_track(tracks, wanted)
        url = urllib.parse.urljoin("https://www.bilibili.com/", tracks[track])
        if not (urllib.parse.urlsplit(url).hostname or "").endswith(
                (".hdslb.com", ".bilibili.com")):
            raise VideoError("Bilibili returned an unexpected subtitle address")
        lines = [(row.get("from", 0), " ".join(row.get("content", "").split()))
                 for row in self.get(url).get("body") or []]
        return caption_result(track, track.startswith("ai-"), lines)


def choose_bilibili_track(tracks, wanted=None):
    """Prefer human subtitles over "ai-" ones, then Chinese over the rest."""
    if not wanted:
        return min(tracks, key=lambda t: (t.startswith("ai-"),
                                          not same_language(track_name(t), "zh")))
    track = match_language([t for t in tracks if not t.startswith("ai-")],
                           [t for t in tracks if t.startswith("ai-")], wanted)
    if not track:
        raise VideoError(f"no {wanted} subtitles, or several that match; "
                         f"available: {', '.join(tracks)}")
    return track


def parse_srt(text):
    lines = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        rows = block.split("\n")
        for i, row in enumerate(rows):
            stamp = re.match(r"(\d+):(\d+):(\d+)[,.]\d+ -->", row)
            if stamp:
                hours, minutes, seconds = map(int, stamp.groups())
                lines.append((hours * 3600 + minutes * 60 + seconds,
                              " ".join(" ".join(rows[i + 1:]).split())))
                break
    return lines


def browser_transcripts(video, parts, wanted, browser):
    """Like Bilibili.transcripts, with cookies yt-dlp reads from a browser."""
    with tempfile.TemporaryDirectory() as folder:
        # A failed run may still have saved some parts.
        _, failure = attempt(lambda: run_ytdlp(
            ["--cookies-from-browser", browser, "--yes-playlist",
             "--playlist-items", ",".join(map(str, parts)),
             "--ignore-errors", "--sleep-requests", str(BILI_PAUSE),
             "--write-subs", "--sub-langs", "all,-danmaku",
             "--output", "p%(playlist_index|1)d.%(ext)s",
             "--", video_url("bilibili", video)],
            cwd=folder, timeout=YTDLP_TIMEOUT + 15 * len(parts)))

        def read(part):
            files = {path.name.split(".")[1]: path
                     for path in Path(folder).glob("p*.*.srt")
                     if re.fullmatch(f"p0*{part}", path.name.split(".")[0])}
            if not files:
                raise VideoError(failure or (
                    f"no subtitles returned for part {part}: it may not exist or "
                    f"have none, or the Bilibili login in {browser} may have "
                    "expired"))
            track = choose_bilibili_track(files, wanted)
            lines = parse_srt(files[track].read_text(encoding="utf-8"))
            return caption_result(track, track.startswith("ai-"), lines)
        return [(part, *attempt(lambda p=part: read(p))) for part in parts]


# --- Commands ---

def clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def format_lines(lines, window=30):
    """Join captions into paragraphs stamped about every `window` seconds."""
    out, start, words = [], None, []
    for when, text in lines:
        if not text:
            continue
        if start is not None and when - start >= window:
            out.append((start, words))
            start, words = None, []
        if start is None:
            start = when
        words.append(text)
    if words:
        out.append((start, words))
    return "\n".join(f"[{clock(at)}] " + " ".join(text) for at, text in out)


def caption_result(track, automatic, lines):
    text = format_lines(lines)
    if not text:
        raise VideoError("the caption file is empty")
    return {"language": track, "automatic": automatic, "characters": len(text),
            "last_timestamp": clock(max(at for at, words in lines if words)),
            "text": text}


def save_new(path, text):
    """Write a new file completely or not at all, never replacing one."""
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=".caption-") as file:
        file.write(text)
        file.flush()
        os.link(file.name, path)


def transcript_job(site, video, parts, args, client, browser):
    """Return one (target, result or None, error or None) entry per part."""
    entries, paths = [], {}
    for part in parts:
        name = f"{site}-{video}" + (f"-p{part:02}" if part else "") + ".txt"
        paths[part] = Path(args.out, name) if args.out else None
    # Skip saved captions before spending a request on them.
    saved = [p for p in parts if paths[p] and paths[p].exists()]
    wanted = [p for p in parts if p not in saved]
    if not wanted:
        fetched = []
    elif site == "youtube":
        fetched = [(None, youtube_transcript(video, args.lang), None)]
    elif browser:
        fetched = browser_transcripts(video, wanted, args.lang, browser)
    else:
        fetched = client.transcripts(video, wanted, args.lang)
    fetched += [(p, None, f"{paths[p]} already exists") for p in saved]

    for part, result, error in sorted(fetched, key=lambda f: parts.index(f[0])):
        url = video_url(site, video) + (f"?p={part}" if part else "")
        if result:
            result = {"site": site, "id": video, "url": url,
                      **({"part": part} if part else {}),
                      "used_login": bool(browser), **result}
            if args.out:
                text = result.pop("text") + "\n"
                _, error = attempt(lambda t=text, p=paths[part]: save_new(p, t))
                result = None if error else {**result, "path": str(paths[part])}
        entries.append((url, result, error))
    return entries


def attempt(function):
    """Return (value, None), or (None, reason) for an expected failure."""
    try:
        return function(), None
    except VideoError as error:
        return None, str(error)
    except OSError as error:
        return None, f"cannot read or write a file: {error}"
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        # Both sites change their responses without notice.
        return None, f"unexpected response: {type(error).__name__}: {error}"


def run_jobs(jobs):
    """Run (site, target, function) jobs; return (site, target, value, error)
    in order.

    YouTube jobs share four workers. Bilibili jobs share one, so its requests
    never overlap.
    """
    with ThreadPoolExecutor(YOUTUBE_WORKERS) as youtube, \
            ThreadPoolExecutor(1) as bilibili:
        pools = {"youtube": youtube, "bilibili": bilibili}
        futures = [pools[site].submit(attempt, function)
                   for site, _, function in jobs]
        return [(site, target, *future.result())
                for (site, target, _), future in zip(jobs, futures)]


def merge_searches(outcomes):
    """Merge result lists by video, noting every query that found each one."""
    merged = {}
    for site, query, found, error in outcomes:
        if error is not None:
            continue
        for result in found:
            entry = merged.setdefault((site, result["id"]),
                                      {**result, "matched_queries": []})
            if query not in entry["matched_queries"]:
                entry["matched_queries"].append(query)
    return list(merged.values())


class Parser(argparse.ArgumentParser):
    """Rejects abbreviated options, so --bili-browser is always spelled out."""

    def __init__(self, **options):
        super().__init__(allow_abbrev=False, **options)


def browser_name(text):
    if (not isinstance(text, str)
            or re.split(r"[+:]", text)[0].lower() not in BROWSERS):
        raise argparse.ArgumentTypeError(
            f"browser must be one of {', '.join(sorted(BROWSERS))}, "
            "optionally followed by :PROFILE")
    return text


def configured_browser():
    """The browser this machine's user allows by default, or None."""
    try:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {CONFIG}: {error}") from None
    if not isinstance(config, dict):
        raise ValueError(f"{CONFIG} must contain a JSON object")  # noqa: TRY004
    if "bili_browser" not in config:
        return None
    try:
        return browser_name(config["bili_browser"])
    except argparse.ArgumentTypeError as error:
        raise ValueError(f"{CONFIG}: {error}") from None


def part_list(text):
    parts = []
    for item in text.split(","):
        found = re.fullmatch(r"([0-9]{1,5})(?:-([0-9]{1,5}))?", item.strip())
        first, last = (int(found[1]), int(found[2] or found[1])) if found else (0, 0)
        if not 1 <= first <= last:
            raise argparse.ArgumentTypeError("use a list such as 1,4,8-10")
        parts.extend(range(first, last + 1))
    parts = sorted(set(parts))
    if len(parts) > PARTS_PER_CALL:
        raise argparse.ArgumentTypeError(f"at most {PARTS_PER_CALL} parts per call")
    return parts


def build_parser():
    def bounded(low, high):
        def convert(text):
            value = int(text)
            if not low <= value <= high:
                raise argparse.ArgumentTypeError(f"must be from {low} to {high}")
            return value
        return convert

    parser = Parser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search", help="search one or both sites")
    search.add_argument("queries", nargs="+", metavar="QUERY")
    search.add_argument("--site", choices=("youtube", "bilibili", "all"),
                        default="all")
    search.add_argument("--limit", type=bounded(1, 50), default=15,
                        help="results per query and site (default 15)")
    details = commands.add_parser("details", help="statistics and structure")
    details.add_argument("urls", nargs="+", metavar="URL")
    comments = commands.add_parser("comments", help="top comments")
    comments.add_argument("url", metavar="URL")
    comments.add_argument("--limit", type=bounded(1, 20), default=10)
    transcript = commands.add_parser("transcript", help="timestamped captions")
    transcript.add_argument("urls", nargs="+", metavar="URL")
    transcript.add_argument("--lang", help="language code, such as en or zh")
    transcript.add_argument("--out", metavar="DIR",
                            help="save each text in this existing directory and "
                                 "print only its path and size")
    transcript.add_argument("--parts", type=part_list, metavar="LIST",
                            help="parts of one Bilibili video, such as 1,4,8-10 "
                                 "(at most "
                                 f"{PARTS_PER_CALL} parts per call in total)")
    login = transcript.add_mutually_exclusive_group()
    login.add_argument("--bili-browser", metavar="NAME", type=browser_name,
                       help="read Bilibili cookies from this browser, so the "
                            f"request runs as your account; overrides {CONFIG}")
    login.add_argument("--anonymous", action="store_true",
                       help="ignore the browser set in that file")
    return parser


def make_jobs(args, parser):
    client = Bilibili()
    if args.command == "search":
        if not all(query.strip() for query in args.queries):
            parser.error("a query is empty")
        sites = ("youtube", "bilibili") if args.site == "all" else (args.site,)
        search = {"youtube": youtube_search, "bilibili": client.search}
        return [(site, query, lambda s=site, q=query: search[s](q, args.limit))
                for site in sites for query in dict.fromkeys(args.queries)]

    urls = [args.url] if args.command == "comments" else args.urls
    try:
        targets = [(url, *parse_url(url)) for url in urls]
    except ValueError as error:
        parser.error(str(error))
    if args.command == "details":
        details = {"youtube": youtube_details, "bilibili": client.details}
        return [(site, url, lambda s=site, v=video: details[s](v))
                for url, site, video, _ in targets]

    if args.command == "comments":
        url, site, video, _ = targets[0]
        comments = {"youtube": youtube_comments, "bilibili": client.comments}
        return [(site, url, lambda: {
            "site": site, "url": url,
            "comments": comments[site](video, args.limit)})]

    videos = {}
    for _, site, video, part in targets:
        wanted = videos.setdefault((site, video), [])
        part = (part or 1) if site == "bilibili" else None
        if part not in wanted:
            wanted.append(part)
    any_bilibili = any(site == "bilibili" for site, _ in videos)
    if args.bili_browser and not any_bilibili:
        parser.error("--bili-browser applies only to Bilibili")
    if args.parts:
        if len(videos) != 1 or not any_bilibili:
            parser.error("--parts needs exactly one Bilibili video")
        videos = dict.fromkeys(videos, args.parts)
    if sum(len(parts) for (site, _), parts in videos.items()
           if site == "bilibili") > PARTS_PER_CALL:
        parser.error(f"at most {PARTS_PER_CALL} Bilibili parts per call")
    if args.out is not None and not args.out:
        parser.error("--out needs a directory")
    if args.out and not Path(args.out).is_dir():
        parser.error(f"--out directory does not exist: {args.out}")
    browser = args.bili_browser
    if any_bilibili and not browser and not args.anonymous:
        try:
            browser = configured_browser()
        except ValueError as error:
            parser.error(str(error))
    return [(site, video_url(site, video),
             lambda s=site, v=video, p=parts: transcript_job(
                 s, v, p, args, client, browser if s == "bilibili" else None))
            for (site, video), parts in videos.items()]


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    outcomes = run_jobs(make_jobs(args, parser))
    if args.command == "transcript":
        # Each job covers one video; report each of its parts.
        outcomes = [entry for site, target, value, error in outcomes
                    for entry in ([(site, target, None, error)] if error is not None
                                  else [(site, *part) for part in value])]
    if args.command == "search":
        results = merge_searches(outcomes)
    else:
        results = [value for _, _, value, error in outcomes if error is None]
    errors = [{"site": site, "target": target, "reason": error}
              for site, target, _, error in outcomes if error is not None]
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump({"results": results, "errors": errors}, sys.stdout,
              ensure_ascii=False, indent=1)
    print()
    return 1 if len(errors) == len(outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
