import shutil
import sys
import tempfile
import unittest

try:
    from io import StringIO
except ImportError:
    from io import StringIO

import echo360.course as course_module
from echo360.course import EchoCloudCourse
from echo360.main import handle_args
from echo360.videos import EchoCloudVideo


class FakeDriver(object):
    def __init__(self, page_source=""):
        self.page_source = page_source
        self.visited = []

    def get(self, url):
        self.visited.append(url)

    def get_cookies(self):
        return []


class RecordingDownloadSingle(object):
    def __init__(self):
        self.calls = []

    def __call__(self, session, single_url, output_dir, filename, pool_size):
        self.calls.append((single_url, filename))
        return True


class CaptureStream(object):
    def __init__(self, name):
        self._name = name
        self._original = None
        self.buffer = StringIO()

    def __enter__(self):
        self._original = getattr(sys, self._name)
        setattr(sys, self._name, self.buffer)
        return self.buffer

    def __exit__(self, exc_type, exc_value, traceback):
        setattr(sys, self._name, self._original)
        return False


def parse_cli(*extra_args):
    argv = ["echo360.py", "00000000-0000-0000-0000-000000000000"] + list(extra_args)
    original_argv = sys.argv
    sys.argv = argv
    try:
        return handle_args()
    finally:
        sys.argv = original_argv


def feed_flags_from_args(args):
    (
        _course_url,
        _course_hostname,
        _output_path,
        _after_date,
        _before_date,
        _username,
        _password,
        _setup_credential,
        _download_binary,
        _webdriver_to_use,
        _interactive_mode,
        _enable_debug,
        _manual,
        alternative_feeds,
        alternative_feed_only,
    ) = args[:15]
    return alternative_feeds, alternative_feed_only


def make_video_json(primary_urls, secondary_urls=None):
    current = {"primaryFiles": [{"s3Url": url} for url in primary_urls]}
    if secondary_urls is not None:
        current["secondaryFiles"] = [{"s3Url": url} for url in secondary_urls]
    return {
        "lesson": {
            "hasVideo": True,
            "hasAvailableVideo": True,
            "video": {"media": {"media": {"current": current}}},
        }
    }


def make_cloud_video(
    video_json=None,
    page_source="",
    alternative_feeds=False,
    alternative_feed_only=False,
):
    video = EchoCloudVideo.__new__(EchoCloudVideo)
    video._driver = FakeDriver(page_source=page_source)
    video.video_json = video_json or {}
    video.hostname = "https://echo360.org"
    video.download_alternative_feeds = alternative_feeds
    video.alternative_feed_only = alternative_feed_only
    return video


def download_and_get_calls(test_case, video, filename="Lecture 1 [title]"):
    output_dir = tempfile.mkdtemp()
    try:
        with CaptureStream("stdout"):
            result = video.download(output_dir, filename)
    finally:
        shutil.rmtree(output_dir)
    test_case.assertTrue(result)
    return list(video.download_single.calls)


class CliParsingTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(feed_flags_from_args(parse_cli()), (False, False))

    def test_alternative_feeds_long_and_short(self):
        self.assertEqual(
            feed_flags_from_args(parse_cli("--alternative_feeds")), (True, False)
        )
        self.assertEqual(feed_flags_from_args(parse_cli("-a")), (True, False))

    def test_alternative_feed_only(self):
        self.assertEqual(
            feed_flags_from_args(parse_cli("--alternative_feed_only")), (False, True)
        )

    def test_alternative_feed_flags_are_mutually_exclusive(self):
        with CaptureStream("stderr") as stderr:
            with self.assertRaises(SystemExit) as ctx:
                parse_cli("--alternative_feeds", "--alternative_feed_only")
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("not allowed with argument", stderr.getvalue())


class CoursePlumbingTests(unittest.TestCase):
    def test_cloud_course_passes_alternative_feed_only_to_videos(self):
        class FakeCloudCourse(EchoCloudCourse):
            def _get_course_data(self):
                return {"data": []}

        recorded = {}

        class RecordingCloudVideos(object):
            def __init__(self, *args, **kwargs):
                recorded["args"] = args
                recorded["kwargs"] = kwargs

        original = course_module.EchoCloudVideos
        course_module.EchoCloudVideos = RecordingCloudVideos
        try:
            course = FakeCloudCourse(
                "00000000-0000-0000-0000-000000000000",
                "https://echo360.org",
                alternative_feed_only=True,
            )
            course.set_driver(object())
            course.get_videos()
        finally:
            course_module.EchoCloudVideos = original
        self.assertTrue(recorded["kwargs"]["alternative_feed_only"])


class FeedSelectionTests(unittest.TestCase):
    def test_default_selects_first_feed_without_numbered_filename(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds(["https://x/hd1.mp4", "https://x/hd2.mp4"]),
            [("https://x/hd1.mp4", None)],
        )

    def test_alternative_feeds_selects_both_numbered_feeds(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds(
                ["https://x/hd1.mp4", "https://x/hd2.mp4"], alternative_feeds=True
            ),
            [("https://x/hd1.mp4", 1), ("https://x/hd2.mp4", 2)],
        )

    def test_alternative_feeds_preserves_single_feed_numbering(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds("https://x/hd1.mp4", alternative_feeds=True),
            [("https://x/hd1.mp4", 1)],
        )

    def test_alternative_feed_only_selects_second_feed(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds(
                ["https://x/hd1.mp4", "https://x/hd2.mp4"], alternative_feed_only=True
            ),
            [("https://x/hd2.mp4", 2)],
        )

    def test_alternative_feed_only_falls_back_to_single_feed(self):
        with CaptureStream("stdout") as stdout:
            selected = EchoCloudVideo._select_feeds(
                ["https://x/hd1.mp4"], alternative_feed_only=True
            )
        self.assertEqual(selected, [("https://x/hd1.mp4", 1)])
        self.assertIn("Only one video feed found", stdout.getvalue())

    def test_alternative_feed_only_accepts_single_url_string(self):
        with CaptureStream("stdout"):
            selected = EchoCloudVideo._select_feeds(
                "https://x/hd1.mp4", alternative_feed_only=True
            )
        self.assertEqual(selected, [("https://x/hd1.mp4", 1)])

    def test_empty_url_list_selects_nothing(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds([], alternative_feed_only=True), []
        )


class DiscoveryTests(unittest.TestCase):
    URL_PREFIX = "https://content.echo360.org/x/"
    LESSON_URL = (
        "https://echo360.org/lesson/00000000-0000-0000-0000-000000000000/classroom"
    )

    def test_from_json_mp4_default_returns_last_primary_url(self):
        video = make_cloud_video(
            video_json=make_video_json(
                [self.URL_PREFIX + "sd1.mp4", self.URL_PREFIX + "hd1.mp4"],
                [self.URL_PREFIX + "sd2.mp4", self.URL_PREFIX + "hd2.mp4"],
            )
        )
        self.assertEqual(
            video._loop_find_m3u8_url(self.LESSON_URL),
            self.URL_PREFIX + "hd1.mp4",
        )

    def test_from_json_mp4_alternative_feeds_returns_primary_and_secondary(self):
        video = make_cloud_video(
            video_json=make_video_json(
                [self.URL_PREFIX + "sd1.mp4", self.URL_PREFIX + "hd1.mp4"],
                [self.URL_PREFIX + "sd2.mp4", self.URL_PREFIX + "hd2.mp4"],
            ),
            alternative_feeds=True,
        )
        self.assertEqual(
            video._loop_find_m3u8_url(self.LESSON_URL),
            [self.URL_PREFIX + "hd1.mp4", self.URL_PREFIX + "hd2.mp4"],
        )

    def test_from_json_mp4_alternative_feed_only_selects_secondary(self):
        video = make_cloud_video(
            video_json=make_video_json(
                [self.URL_PREFIX + "sd1.mp4", self.URL_PREFIX + "hd1.mp4"],
                [self.URL_PREFIX + "sd2.mp4", self.URL_PREFIX + "hd2.mp4"],
            ),
            alternative_feed_only=True,
        )
        candidates = video._loop_find_m3u8_url(self.LESSON_URL)
        self.assertEqual(
            candidates, [self.URL_PREFIX + "hd1.mp4", self.URL_PREFIX + "hd2.mp4"]
        )
        self.assertEqual(
            EchoCloudVideo._select_feeds(candidates, alternative_feed_only=True),
            [(self.URL_PREFIX + "hd2.mp4", 2)],
        )

    def test_from_json_mp4_alternative_modes_single_feed_returns_primary(self):
        for kwargs in (
            {"alternative_feeds": True},
            {"alternative_feed_only": True},
        ):
            video = make_cloud_video(
                video_json=make_video_json([self.URL_PREFIX + "hd1.mp4"]),
                **kwargs
            )
            self.assertEqual(
                video._loop_find_m3u8_url(self.LESSON_URL),
                [self.URL_PREFIX + "hd1.mp4"],
            )

    def test_from_json_mp4_alternative_modes_empty_secondary_returns_primary(self):
        video = make_cloud_video(
            video_json=make_video_json(
                [self.URL_PREFIX + "hd1.mp4"], secondary_urls=[]
            ),
            alternative_feed_only=True,
        )
        self.assertEqual(
            video._loop_find_m3u8_url(self.LESSON_URL),
            [self.URL_PREFIX + "hd1.mp4"],
        )

    def test_brute_force_m3u8_order_is_deterministic(self):
        urls = [
            self.URL_PREFIX + "s1_av.m3u8",
            self.URL_PREFIX + "s2_av.m3u8",
            self.URL_PREFIX + "s3_av.m3u8",
            self.URL_PREFIX + "s4_av.m3u8",
        ]
        expected = sorted(urls, reverse=True)[:2]
        page_orders = [
            urls,
            list(reversed(urls)),
            [urls[1], urls[3], urls[0], urls[2]],
        ]
        for page_urls in page_orders:
            page_source = "".join(
                '<video src="{}"></video>'.format(url) for url in page_urls
            )
            video = make_cloud_video(page_source=page_source)
            discovered = video._loop_find_m3u8_url(self.LESSON_URL)
            self.assertEqual(discovered, expected)
            self.assertEqual(
                EchoCloudVideo._select_feeds(discovered),
                [(expected[0], None)],
            )
            self.assertEqual(
                EchoCloudVideo._select_feeds(discovered, alternative_feed_only=True),
                [(expected[1], 2)],
            )

    def test_brute_force_m3u8_orders_numeric_stream_ids(self):
        urls = [
            self.URL_PREFIX + "s1_av.m3u8",
            self.URL_PREFIX + "s2_av.m3u8",
            self.URL_PREFIX + "s9_av.m3u8",
            self.URL_PREFIX + "s10_av.m3u8",
        ]
        page_source = "".join(
            '<video src="{}"></video>'.format(url)
            for url in [urls[2], urls[0], urls[3], urls[1]]
        )
        video = make_cloud_video(page_source=page_source)
        discovered = video._loop_find_m3u8_url(self.LESSON_URL)
        self.assertEqual(
            discovered,
            [self.URL_PREFIX + "s10_av.m3u8", self.URL_PREFIX + "s9_av.m3u8"],
        )
        self.assertEqual(
            EchoCloudVideo._select_feeds(discovered),
            [(self.URL_PREFIX + "s10_av.m3u8", None)],
        )
        self.assertEqual(
            EchoCloudVideo._select_feeds(discovered, alternative_feed_only=True),
            [(self.URL_PREFIX + "s9_av.m3u8", 2)],
        )

    def test_brute_force_mp4_groups_quality_variants_into_one_feed(self):
        for page_urls in (
            ["hd1.mp4", "sd1.mp4"],
            ["sd1.mp4", "hd1.mp4"],
        ):
            page_source = "".join(
                '<video src="{}"></video>'.format(self.URL_PREFIX + name)
                for name in page_urls
            )
            video = make_cloud_video(page_source=page_source)
            discovered = video._loop_find_m3u8_url(self.LESSON_URL)
            self.assertEqual(discovered, [self.URL_PREFIX + "hd1.mp4"])
            self.assertEqual(
                EchoCloudVideo._select_feeds(discovered),
                [(self.URL_PREFIX + "hd1.mp4", None)],
            )
            self.assertEqual(
                EchoCloudVideo._select_feeds(discovered, alternative_feeds=True),
                [(self.URL_PREFIX + "hd1.mp4", 1)],
            )
            with CaptureStream("stdout") as stdout:
                selected = EchoCloudVideo._select_feeds(
                    discovered, alternative_feed_only=True
                )
            self.assertEqual(selected, [(self.URL_PREFIX + "hd1.mp4", 1)])
            self.assertIn("Only one video feed found", stdout.getvalue())

    def test_brute_force_mp4_selects_best_quality_per_feed(self):
        names = ["sd1.mp4", "hd1.mp4", "sd2.mp4", "hd2.mp4"]
        page_source = "".join(
            '<video src="{}"></video>'.format(self.URL_PREFIX + name)
            for name in [names[2], names[1], names[3], names[0]]
        )
        video = make_cloud_video(page_source=page_source)
        discovered = video._loop_find_m3u8_url(self.LESSON_URL)
        self.assertEqual(
            discovered,
            [self.URL_PREFIX + "hd1.mp4", self.URL_PREFIX + "hd2.mp4"],
        )
        self.assertEqual(
            EchoCloudVideo._select_feeds(discovered),
            [(self.URL_PREFIX + "hd1.mp4", None)],
        )
        self.assertEqual(
            EchoCloudVideo._select_feeds(discovered, alternative_feeds=True),
            [(self.URL_PREFIX + "hd1.mp4", 1), (self.URL_PREFIX + "hd2.mp4", 2)],
        )
        self.assertEqual(
            EchoCloudVideo._select_feeds(discovered, alternative_feed_only=True),
            [(self.URL_PREFIX + "hd2.mp4", 2)],
        )

    def test_brute_force_mp4_orders_feed_numbers_numerically(self):
        page_source = "".join(
            '<video src="{}"></video>'.format(self.URL_PREFIX + name)
            for name in ["hd10.mp4", "hd2.mp4", "hd1.mp4"]
        )
        video = make_cloud_video(page_source=page_source)
        discovered = video._loop_find_m3u8_url(self.LESSON_URL)
        self.assertEqual(
            discovered,
            [self.URL_PREFIX + "hd1.mp4", self.URL_PREFIX + "hd2.mp4"],
        )

    def test_brute_force_mp4_unmatched_urls_keep_sorted_fallback(self):
        page_source = "".join(
            '<video src="{}"></video>'.format(self.URL_PREFIX + name)
            for name in ["b.mp4", "c.mp4", "a.mp4"]
        )
        video = make_cloud_video(page_source=page_source)
        discovered = video._loop_find_m3u8_url(self.LESSON_URL)
        self.assertEqual(
            discovered,
            [self.URL_PREFIX + "a.mp4", self.URL_PREFIX + "b.mp4"],
        )

    def test_brute_force_mp4_mixed_page_keeps_sorted_fallback(self):
        for page_urls in (
            ["hd1.mp4", "slides.mp4"],
            ["slides.mp4", "hd1.mp4"],
        ):
            page_source = "".join(
                '<video src="{}"></video>'.format(self.URL_PREFIX + name)
                for name in page_urls
            )
            video = make_cloud_video(page_source=page_source)
            discovered = video._loop_find_m3u8_url(self.LESSON_URL)
            self.assertEqual(
                discovered,
                [self.URL_PREFIX + "hd1.mp4", self.URL_PREFIX + "slides.mp4"],
            )
            self.assertEqual(
                EchoCloudVideo._select_feeds(discovered),
                [(self.URL_PREFIX + "hd1.mp4", None)],
            )
            self.assertEqual(
                EchoCloudVideo._select_feeds(discovered, alternative_feeds=True),
                [
                    (self.URL_PREFIX + "hd1.mp4", 1),
                    (self.URL_PREFIX + "slides.mp4", 2),
                ],
            )

    def test_brute_force_mp4_mixed_page_with_numbered_feeds_keeps_base_order(self):
        page_source = "".join(
            '<video src="{}"></video>'.format(self.URL_PREFIX + name)
            for name in ["hd2.mp4", "slides.mp4", "hd1.mp4"]
        )
        video = make_cloud_video(page_source=page_source)
        discovered = video._loop_find_m3u8_url(self.LESSON_URL)
        self.assertEqual(
            discovered,
            [self.URL_PREFIX + "hd1.mp4", self.URL_PREFIX + "hd2.mp4"],
        )


class DownloadFilenameTests(unittest.TestCase):
    def make_video(self, urls, alternative_feeds=False, alternative_feed_only=False):
        video = make_cloud_video(
            alternative_feeds=alternative_feeds,
            alternative_feed_only=alternative_feed_only,
        )
        video._url = urls
        video.download_single = RecordingDownloadSingle()
        return video

    def test_default_downloads_first_feed_with_plain_filename(self):
        video = self.make_video(["https://x/hd1.mp4", "https://x/hd2.mp4"])
        self.assertEqual(
            download_and_get_calls(self, video),
            [("https://x/hd1.mp4", "Lecture 1 [title]")],
        )

    def test_alternative_feeds_downloads_both_with_numbered_filenames(self):
        video = self.make_video(
            ["https://x/hd1.mp4", "https://x/hd2.mp4"], alternative_feeds=True
        )
        self.assertEqual(
            download_and_get_calls(self, video),
            [
                ("https://x/hd1.mp4", "Lecture 1 [title]1"),
                ("https://x/hd2.mp4", "Lecture 1 [title]2"),
            ],
        )

    def test_alternative_feed_only_downloads_second_feed_as_number_two(self):
        video = self.make_video(
            ["https://x/hd1.mp4", "https://x/hd2.mp4"], alternative_feed_only=True
        )
        self.assertEqual(
            download_and_get_calls(self, video),
            [("https://x/hd2.mp4", "Lecture 1 [title]2")],
        )

    def test_alternative_feed_only_single_feed_falls_back_to_number_one(self):
        video = self.make_video(["https://x/hd1.mp4"], alternative_feed_only=True)
        self.assertEqual(
            download_and_get_calls(self, video),
            [("https://x/hd1.mp4", "Lecture 1 [title]1")],
        )

    def test_alternative_feed_only_uses_secondary_feed_from_json_discovery(self):
        video = make_cloud_video(
            video_json=make_video_json(
                ["https://x/sd1.mp4", "https://x/hd1.mp4"],
                ["https://x/sd2.mp4", "https://x/hd2.mp4"],
            ),
            alternative_feed_only=True,
        )
        video._url = video._loop_find_m3u8_url(
            "https://echo360.org/lesson/00000000-0000-0000-0000-000000000000/classroom"
        )
        video.download_single = RecordingDownloadSingle()
        self.assertEqual(
            download_and_get_calls(self, video),
            [("https://x/hd2.mp4", "Lecture 1 [title]2")],
        )
