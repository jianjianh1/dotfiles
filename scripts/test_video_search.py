"""Offline tests for ai/skills/video-search/scripts/video_search.py."""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

SCRIPT = (Path(__file__).resolve().parent.parent
          / "ai/skills/video-search/scripts/video_search.py")
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("video_search", SCRIPT)
vs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vs)

BV = "BV1Ey4y147xn"
BILI_URL = f"https://www.bilibili.com/video/{BV}"
YT_URL = "https://www.youtube.com/watch?v=49DzPT9HFJM"
SEARCH = {"code": 0, "data": {"result": [
    {"type": "video", "bvid": BV, "title": '<em class="keyword">线性代数</em> &amp; 课',
     "author": "a", "play": 2000, "like": 100, "favorites": 200, "review": 3,
     "duration": "293:4", "pubdate": 1617891782},
    {"type": "ketang", "bvid": "", "title": "paid course"},
    {"type": "video", "bvid": "BV1d7wAzsE8V", "title": "paid", "is_pay": 1},
]}}
VIEW = {"code": 0, "data": {
    "bvid": BV, "aid": 1, "title": "t", "pubdate": 1617891782, "duration": 9,
    "copyright": 1, "owner": {"mid": 7, "name": "a"},
    "stat": {"view": 1000, "like": 50, "favorite": 40, "coin": 30, "reply": 2},
    "pages": [{"page": 1, "cid": 11, "part": "p1", "duration": 4},
              {"page": 2, "cid": 12, "part": "p2", "duration": 5}]}}
LOGIN = {"code": 0, "data": {"need_login_subtitle": True,
                             "subtitle": {"subtitles": []}}}


def http_error(code):
    return urllib.error.HTTPError("u", code, "m", {}, None)


class VideoSearchTest(unittest.TestCase):
    def setUp(self):
        self.urls, self.commands, self.home = [], [], None
        self.responses = {}        # URL substring: response or list of them
        self.ytdlp = lambda args: (0, "{}", "")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / "config.json"
        for patcher in (
                mock.patch.object(vs, "CONFIG", self.config),
                mock.patch.object(vs.Bilibili, "fetch", autospec=True,
                                  side_effect=self.fake_fetch),
                mock.patch.object(vs.subprocess, "run", self.fake_run),
                mock.patch.object(vs, "BILI_PAUSE", 0)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_fetch(self, client, url):
        self.urls.append(url)
        if url == vs.BILI_HOME:
            if self.home:
                raise self.home
            return b""
        for part, response in self.responses.items():
            if part in url:
                if isinstance(response, list):
                    response = response.pop(0)
                if isinstance(response, Exception):
                    raise response
                return json.dumps(response).encode()
        raise AssertionError(f"unexpected request: {url}")

    def fake_run(self, command, cwd=None, **options):
        self.commands.append(command)
        self.assertNotIn("shell", options)
        self.assertIn("timeout", options)
        self.assertIn("--no-config", command)
        self.assertIn("--skip-download", command)
        self.cwd = cwd
        code, out, err = self.ytdlp(command)
        return mock.Mock(returncode=code, stdout=out, stderr=err)

    def run_main(self, *argv):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with contextlib.redirect_stdout(out):
            status = vs.main(list(argv))
            out.flush()
        data = json.loads(raw.getvalue())
        self.assertEqual(set(data), {"results", "errors"})
        return status, data["results"], data["errors"]

    def assert_usage_error(self, *argv):
        with contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as caught:
            vs.main(list(argv))
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual((self.urls, self.commands), ([], []))

    def test_bilibili_search_parses_filters_and_merges(self):
        self.responses = {"search/type": SEARCH}
        status, results, errors = self.run_main(
            "search", "q1", "q2", "--site", "bilibili")
        self.assertEqual((status, errors, len(results)), (0, [], 1))
        self.assertEqual(results[0]["title"], "线性代数 & 课")
        self.assertEqual(results[0]["duration_s"], 293 * 60 + 4)
        self.assertEqual(results[0]["matched_queries"], ["q1", "q2"])
        self.assertEqual(results[0]["engagement"]["favorites_per_view"], 0.1)

    def test_youtube_search_skips_channels(self):
        entries = [None, {"ie_key": "Youtube", "id": "49DzPT9HFJM", "title": "t"},
                   {"ie_key": "YoutubeTab", "id": "UCWSzrChBNMVx-5uLvAVTuwA"}]
        self.ytdlp = lambda c: (0, json.dumps({"entries": entries}), "")
        status, results, _ = self.run_main(
            "search", "--site", "youtube", "--", "-x")
        self.assertEqual((status, [r["url"] for r in results]), (0, [YT_URL]))
        self.assertEqual(self.commands[0][-2:], ["--", "ytsearch15:-x"])

    def test_empty_search_succeeds(self):
        self.responses = {"search/type": {"code": 0, "data": {}}}
        self.assertEqual(self.run_main("search", "q", "--site", "bilibili"),
                         (0, [], []))

    def test_partial_and_total_failure(self):
        self.responses = {"search/type": SEARCH}
        self.ytdlp = lambda c: (1, "", "WARNING: x\nERROR: blocked\n")
        status, results, errors = self.run_main("search", "q")
        self.assertEqual((status, len(results)), (0, 1))
        self.assertEqual(errors, [{"site": "youtube", "target": "q",
                                   "reason": "ERROR: blocked"}])
        status, results, errors = self.run_main("search", "q", "--site", "youtube")
        self.assertEqual((status, results, len(errors)), (1, [], 1))

    def test_missing_ytdlp_and_timeout_are_reported(self):
        for failure, text in (
                (FileNotFoundError(), "not installed"),
                (PermissionError("denied"), "cannot run"),
                (vs.subprocess.TimeoutExpired("yt-dlp", 90), "timed out")):
            with mock.patch.object(vs.subprocess, "run", side_effect=failure):
                status, _, errors = self.run_main("details", YT_URL)
            self.assertEqual(status, 1)
            self.assertIn(text, errors[0]["reason"])

    def test_missing_youtube_video_is_an_error(self):
        self.ytdlp = lambda c: (0, '{"title": "youtube video #x"}', "")
        for command in ("details", "comments", "transcript"):
            status, results, errors = self.run_main(command, YT_URL)
            self.assertEqual((status, results), (1, []))
            self.assertIn("unavailable", errors[0]["reason"])

    def test_412_refreshes_cookies_once(self):
        self.responses = {"search/type": [http_error(412), SEARCH]}
        status, results, _ = self.run_main("search", "q", "--site", "bilibili")
        self.assertEqual((status, len(results)), (0, 1))
        self.assertEqual(self.urls.count(vs.BILI_HOME), 2)

    def test_412_twice_stops_further_requests(self):
        self.responses = {"search/type": http_error(412)}
        status, _, errors = self.run_main("search", "a", "b", "--site", "bilibili")
        self.assertEqual((status, len(errors)), (1, 2))
        self.assertIn("412", errors[0]["reason"])
        self.assertEqual(sum("search/type" in u for u in self.urls), 2)

    def test_412_from_home_page_stops_further_requests(self):
        self.home = http_error(412)
        status, _, errors = self.run_main("search", "a", "b", "--site", "bilibili")
        self.assertEqual((status, len(errors)), (1, 2))
        self.assertIn("412", errors[1]["reason"])
        self.assertEqual(self.urls, [vs.BILI_HOME] * 2)

    def test_subtitle_412_is_retried(self):
        player = {"code": 0, "data": {"subtitle": {"subtitles": [
            {"lan": "ai-zh", "subtitle_url": "//aisubtitle.hdslb.com/x"}]}}}
        self.responses = {
            "web-interface/view": VIEW, "player/v2": player,
            "hdslb.com": [http_error(412), {"body": [{"from": 1.5, "content": "好"}]}]}
        status, results, _ = self.run_main("transcript", BILI_URL)
        self.assertEqual((status, results[0]["text"]), (0, "[0:00:01] 好"))

    def test_youtube_transcript_reuses_the_first_answer(self):
        info = {"channel": "c", "language": "en", "subtitles": {"en": []}}

        def answer(command):
            if "--dump-single-json" in command:
                return 0, json.dumps(info), ""
            saved = Path(command[command.index("--load-info-json") + 1])
            self.assertEqual(json.loads(saved.read_text()), info)
            Path(self.cwd, "caption.en.json3").write_text(json.dumps(
                {"events": [{"tStartMs": 0, "segs": [{"utf8": "hi"}]}]}))
            return 0, "", ""
        self.ytdlp = answer
        status, results, _ = self.run_main("transcript", YT_URL)
        self.assertEqual((status, results[0]["text"]), (0, "[0:00:00] hi"))
        self.assertFalse(Path(self.cwd).exists())

    def test_api_error_captcha_and_changed_shape_are_reported(self):
        for response, text in (
                ({"code": -404, "message": "nope"}, "-404"),
                ({"code": 0, "data": {"v_voucher": "v"}}, "captcha"),
                ({"code": 0, "data": {"result": ["odd"]}}, "unexpected response"),
                (http_error(500), "HTTP 500")):
            self.responses = {"search/type": response}
            status, _, errors = self.run_main("search", "q", "--site", "bilibili")
            self.assertEqual(status, 1)
            self.assertIn(text, errors[0]["reason"])

    def test_bilibili_details(self):
        self.responses = {"web-interface/view": VIEW, "relation/stat": http_error(500)}
        status, results, errors = self.run_main("details", BILI_URL)
        self.assertEqual((status, errors), (0, []))
        self.assertEqual(results[0]["engagement"]["coins_per_view"], 0.03)
        self.assertEqual([p["part"] for p in results[0]["parts"]], [1, 2])
        self.assertIsNone(results[0]["followers"])
        self.assertIn("500", results[0]["followers_error"])

    def test_engagement_thresholds(self):
        day = 86400
        young = vs.engagement(999, 0.5 * day, now=89 * day, likes=99)
        self.assertTrue(young["weak_evidence"] and young["recent"])
        old = vs.engagement(1000, 1, now=100 * day + 1, likes=None)
        self.assertFalse(old["weak_evidence"] or old["recent"])
        self.assertEqual(old["views_per_day"], 10.0)
        self.assertNotIn("likes_per_view", old)
        self.assertEqual(vs.engagement(0, None, likes=0), {})

    def test_urls(self):
        for url, expected in {
                "https://youtu.be/49DzPT9HFJM?t=3": ("youtube", "49DzPT9HFJM", None),
                "https://youtube.com/shorts/49DzPT9HFJM": ("youtube", "49DzPT9HFJM", None),
                BILI_URL + "/?p=3": ("bilibili", BV, 3),
                "https://m.bilibili.com/video/av170001": ("bilibili", "av170001", None),
        }.items():
            self.assertEqual(vs.parse_url(url), expected)
        for url in ("file:///etc/passwd", "https://example.com/watch?v=49DzPT9HFJM",
                    "https://youtube.com.evil.test/watch?v=49DzPT9HFJM",
                    "https://www.youtube.com/watch?v=--exec",
                    "https://www.bilibili.com/bangumi/play/ep1", "--exec=x"):
            self.assert_usage_error("details", "--", url)

    def test_invalid_options(self):
        self.assert_usage_error("search", " ")
        self.assert_usage_error("search", "q", "--limit", "0")
        self.assert_usage_error("transcript", BILI_URL, "--bili-browser", "curl")
        self.assert_usage_error("transcript", BILI_URL, "--bili", "chrome")
        self.assert_usage_error("transcript", YT_URL, "--bili-browser", "chrome")

    def test_bilibili_transcript_is_anonymous_by_default(self):
        self.responses = {"web-interface/view": VIEW, "player/v2": LOGIN}
        status, _, errors = self.run_main("transcript", BILI_URL + "?p=2")
        self.assertEqual(status, 1)
        self.assertIn("login required", errors[0]["reason"])
        self.assertIn("cid=12", self.urls[-1])
        self.assertEqual(self.commands, [])

    def test_bilibili_transcript_with_browser(self):
        self.ytdlp = self.write_parts(2)
        status, results, _ = self.run_main(
            "transcript", BILI_URL, "--parts", "2", "--bili-browser", "chrome")
        self.assertEqual((status, results[0]["language"]), (0, "zh-CN"))
        self.assertEqual(results[0]["text"], "[0:01:05] 人工")
        command = self.commands[0]
        self.assertEqual(command[command.index("--cookies-from-browser") + 1], "chrome")
        self.assertEqual(command[command.index("--playlist-items") + 1], "2")
        self.assertEqual((command[-1], results[0]["url"]),
                         (BILI_URL, BILI_URL + "?p=2"))
        self.assertTrue(results[0]["used_login"])
        self.assertFalse(Path(self.cwd).exists())

    def write_parts(self, *parts, status=0, error=""):
        """A fake yt-dlp run that saves subtitles for these parts."""
        def write(command):
            for part in parts:
                for lang, text in (("ai-zh", "自动"), ("zh-CN", "人工")):
                    Path(self.cwd, f"p{part}.{lang}.srt").write_text(
                        f"1\n00:01:05,000 --> 00:01:06,000\n{text}\n",
                        encoding="utf-8")
            return status, "", error
        return write

    def youtube_captions(self, command):
        """A fake yt-dlp that has English captions for any video."""
        if "--dump-single-json" in command:
            return 0, '{"channel": "c", "language": "en", "subtitles": {"en": []}}', ""
        Path(self.cwd, "caption.en.json3").write_text(json.dumps(
            {"events": [{"tStartMs": 61000, "segs": [{"utf8": "hi"}]}]}))
        return 0, "", ""

    def test_parts_share_one_run_and_missing_ones_are_errors(self):
        # yt-dlp fails overall, but parts 1 and 12 arrived before that.
        self.ytdlp = self.write_parts(1, 12, status=1, error="ERROR: part 3 broke")
        status, results, errors = self.run_main(
            "transcript", BILI_URL, "--parts", "12,1,3", "--bili-browser", "brave")
        self.assertEqual((status, len(self.commands)), (0, 1))
        self.assertEqual([r["part"] for r in results], [1, 12])
        self.assertEqual(errors, [{"site": "bilibili", "target": BILI_URL + "?p=3",
                                   "reason": "ERROR: part 3 broke"}])
        self.ytdlp = self.write_parts()
        status, results, errors = self.run_main(
            "transcript", BILI_URL, "--parts", "1-2", "--bili-browser", "brave")
        self.assertEqual((status, results, len(errors)), (1, [], 2))
        self.assertIn("may have expired", errors[0]["reason"])

    def test_one_malformed_part_keeps_the_others(self):
        def write(command):
            self.write_parts(1)(command)
            Path(self.cwd, "p2.ai-zh.srt").write_bytes(b"\xff\xfe")
            return 0, "", ""
        self.ytdlp = write
        status, results, errors = self.run_main(
            "transcript", BILI_URL, "--parts", "1,2", "--bili-browser", "brave")
        self.assertEqual((status, len(results), len(errors)), (0, 1, 1))

        player = {"code": 0, "data": {"subtitle": {"subtitles": [
            {"lan": "ai-zh", "subtitle_url": "//aisubtitle.hdslb.com/x"}]}}}
        self.responses = {
            "web-interface/view": VIEW, "player/v2": player,
            "hdslb.com": [{"body": [{"from": 1, "content": "好"}]}, {"body": ["odd"]}]}
        status, results, errors = self.run_main(
            "transcript", BILI_URL, "--parts", "1,2")
        self.assertEqual((status, len(results), len(errors)), (0, 1, 1))

    def test_part_limit_covers_all_videos(self):
        other = "https://www.bilibili.com/video/BV1d7wAzsE8V"
        urls = [f"{base}?p={n}" for base in (BILI_URL, other) for n in range(1, 8)]
        self.assert_usage_error("transcript", *urls)

    def test_regional_tracks(self):
        info = {"language": "en",
                "automatic_captions": dict.fromkeys(("en-US-orig", "en-GB-orig"))}
        with self.assertRaisesRegex(vs.VideoError, "en-US-orig .*en-GB-orig"):
            vs.choose_caption(info)
        self.assertEqual(vs.choose_caption(info, "en-GB"), ("en-GB-orig", True))
        info = {"language": "en-GB",
                "subtitles": dict.fromkeys(("en-US", "en-GB"))}
        self.assertEqual(vs.choose_caption(info), ("en-GB", False))
        with self.assertRaisesRegex(vs.VideoError, "several.*en-US, en-GB"):
            vs.choose_caption(info, "en")

    def test_regional_bilibili_tracks(self):
        both = ["zh-Hans", "zh-Hant", "ai-zh"]
        for tracks, wanted, expected in (
                (both, "zh-Hant", "zh-Hant"),
                (both, "ai-zh", "ai-zh"),
                (["zh-Hans", "ai-zh-Hant"], "zh-Hant", "ai-zh-Hant"),
                (["zh-Hans", "ai-zh"], "zh", "zh-Hans"),
                (["en-US", "ai-zh"], "en-GB", "en-US")):
            with self.subTest(wanted=wanted, tracks=tracks):
                self.assertEqual(vs.choose_bilibili_track(tracks, wanted), expected)
        with self.assertRaisesRegex(vs.VideoError, "several"):
            vs.choose_bilibili_track(both, "zh")

    def test_part_lists(self):
        self.assertEqual(vs.part_list("4,1,8-10,9"), [1, 4, 8, 9, 10])
        self.assertEqual(len(vs.part_list("1-12")), 12)
        for bad in ("", "0", "3-1", "a", "1,,2", "1-13", "-1"):
            self.assert_usage_error("transcript", BILI_URL, f"--parts={bad}")
        self.assert_usage_error("transcript", YT_URL, "--parts", "1")
        self.assert_usage_error("transcript", BILI_URL, YT_URL, "--parts", "1")

    def test_out_saves_each_video_once(self):
        self.ytdlp = self.youtube_captions
        self.responses = {"web-interface/view": VIEW, "player/v2": LOGIN}
        argv = ("transcript", YT_URL, "https://youtu.be/49DzPT9HFJM", BILI_URL,
                "--out", str(self.folder))
        status, results, errors = self.run_main(*argv)
        self.assertEqual((status, len(results), len(errors)), (0, 1, 1))
        path = self.folder / "youtube-49DzPT9HFJM.txt"
        self.assertEqual(path.read_text(), "[0:01:01] hi\n")
        self.assertEqual((results[0]["path"], results[0]["characters"],
                          results[0]["last_timestamp"]), (str(path), 12, "0:01:01"))
        self.assertNotIn("text", results[0])
        self.assertEqual(len(self.commands), 2)      # one lookup, one download

        path.write_text("mine")
        status, results, errors = self.run_main(*argv)
        self.assertEqual((status, results, len(errors)), (1, [], 2))
        self.assertIn("already exists", errors[0]["reason"])
        self.assertEqual((path.read_text(), len(self.commands)), ("mine", 2))

    def test_out_failures(self):
        self.assert_usage_error("transcript", YT_URL, "--out",
                                str(self.folder / "missing"))
        self.ytdlp = self.youtube_captions
        self.assert_usage_error("transcript", YT_URL, "--out", "")
        with mock.patch.object(vs.os, "link", side_effect=OSError("disk full")):
            status, results, errors = self.run_main(
                "transcript", YT_URL, "--out", str(self.folder))
        self.assertEqual((status, results), (1, []))
        self.assertIn("disk full", errors[0]["reason"])
        self.assertEqual(list(self.folder.iterdir()), [])     # nothing partial
        self.assertEqual(self.run_main("transcript", YT_URL, "--out",
                                       str(self.folder))[0], 0)

    def used_browser(self, *argv):
        self.commands.clear()
        self.ytdlp = self.write_parts(1)
        self.run_main("transcript", BILI_URL, *argv)
        if not self.commands:
            return None
        command = self.commands[0]
        return command[command.index("--cookies-from-browser") + 1]

    def test_local_setting(self):
        self.responses = {"web-interface/view": VIEW, "player/v2": LOGIN}
        self.assertIsNone(self.used_browser())
        self.config.write_text('{"other": 1}')
        self.assertIsNone(self.used_browser())
        self.config.write_text('{"bili_browser": "brave"}')
        self.assertEqual(self.used_browser(), "brave")
        self.assertEqual(self.used_browser("--bili-browser", "firefox"), "firefox")
        self.assertIsNone(self.used_browser("--anonymous"))
        self.urls.clear()
        self.commands.clear()
        self.assert_usage_error("transcript", BILI_URL, "--anonymous",
                                "--bili-browser", "brave")

    def test_malformed_setting_is_an_error(self):
        for text in ("{", "[]", '{"bili_browser": "curl"}', '{"bili_browser": 3}'):
            self.config.write_text(text)
            self.assert_usage_error("transcript", BILI_URL)

    def test_setting_applies_only_to_bilibili_captions(self):
        self.config.write_text('{"bili_browser": "brave"}')
        self.responses = {"web-interface/view": VIEW, "relation/stat": VIEW,
                          "v2/reply": {"code": 0, "data": {}}, "search/type": SEARCH}
        self.run_main("details", BILI_URL)
        self.run_main("comments", BILI_URL)
        self.run_main("search", "q", "--site", "bilibili")
        self.assertEqual(self.commands, [])
        self.ytdlp = self.youtube_captions
        _, results, _ = self.run_main("transcript", YT_URL)
        self.assertFalse(results[0]["used_login"])
        for command in self.commands:
            self.assertNotIn("--cookies-from-browser", command)

    def test_dubbed_audio(self):
        dubs = dict.fromkeys(("ar-orig", "de-DE-orig", "en-orig", "en"))
        info = {"language": "en-US", "automatic_captions": dubs}
        self.assertEqual(vs.choose_caption(info), ("en-orig", True))
        with self.assertRaises(vs.VideoError):
            vs.choose_caption(info, "ar")            # a dub, not the speaker
        for language in (None, "ja"):
            info["language"] = language
            with self.assertRaisesRegex(vs.VideoError, "ar-orig .*en-orig"):
                vs.choose_caption(info)
            self.assertEqual(vs.choose_caption(info, "en"), ("en-orig", True))

    def test_only_bilibili_transcripts_use_cookies(self):
        self.run_main("details", YT_URL)
        self.run_main("comments", YT_URL)
        self.run_main("search", "q", "--site", "youtube")
        self.assertEqual(len(self.commands), 3)
        for command in self.commands:
            self.assertFalse([a for a in command if "cookies" in a])

    def test_caption_choice(self):
        info = {"language": "en", "subtitles": {"live_chat": [], "fr": []},
                "automatic_captions": {"en-orig": [], "en": [], "zh-Hans": []}}
        self.assertEqual(vs.choose_caption(info), ("en-orig", True))
        self.assertEqual(vs.choose_caption(info, "fr"), ("fr", False))
        with self.assertRaisesRegex(vs.VideoError, "available: fr, en-orig"):
            vs.choose_caption(info, "zh")      # machine translation only
        info["subtitles"]["en-GB"] = []
        self.assertEqual(vs.choose_caption(info), ("en-GB", False))

    def test_spoken_language_prefers_the_original_track(self):
        for language, tracks, expected in (
                ("en", ("fr-orig", "en"), "fr-orig"),
                ("en-US", ("en-orig", "en"), "en-orig"),
                ("fr", ("en-orig", "fr-orig"), "fr-orig")):
            info = {"language": language,
                    "automatic_captions": {key: [] for key in tracks}}
            self.assertEqual(vs.choose_caption(info), (expected, True))

    def test_missing_captions_are_requested_twice(self):
        self.ytdlp = lambda c: (0, '{"channel": "c"}', "")
        status, _, errors = self.run_main("transcript", YT_URL)
        self.assertEqual((status, len(self.commands)), (1, 2))
        self.assertIn("available: none", errors[0]["reason"])

    def test_empty_answers_are_errors(self):
        self.responses = {"web-interface/view": {"code": 0, "data": {}}}
        status, results, errors = self.run_main("details", BILI_URL)
        self.assertEqual((status, results), (1, []))
        self.assertIn("no data", errors[0]["reason"])
        with self.assertRaisesRegex(vs.VideoError, "empty"):
            vs.caption_result("x", False, vs.parse_srt("not a caption"))
        with self.assertRaisesRegex(vs.VideoError, "empty"):
            vs.caption_result("x", False, vs.parse_json3('{"events": []}'))

    def test_caption_parsing(self):
        text = json.dumps({"events": [
            {"tStartMs": 0}, {"tStartMs": 500, "segs": [{"utf8": "a"}, {"utf8": " b"}]},
            {"tStartMs": 900, "segs": [{"utf8": "\n"}]},
            {"tStartMs": 3661000, "segs": [{"utf8": "c"}]}]})
        self.assertEqual(vs.format_lines(vs.parse_json3(text)),
                         "[0:00:00] a b\n[1:01:01] c")


if __name__ == "__main__":
    unittest.main()
