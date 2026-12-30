import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from echo360.course import EchoCloudCourse
from echo360.main import handle_args
from echo360.videos import EchoCloudVideo


class FakeDriver(object):
    def get_cookies(self):
        return []


def parse_cli(*extra_args):
    argv = ["echo360.py", "00000000-0000-0000-0000-000000000000"] + list(extra_args)
    with mock.patch.object(sys, "argv", argv):
        return handle_args()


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
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as ctx:
                parse_cli("--alternative_feeds", "--alternative_feed_only")
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("not allowed with argument", stderr.getvalue())


class CoursePlumbingTests(unittest.TestCase):
    def test_cloud_course_passes_alternative_feed_only_to_videos(self):
        course = EchoCloudCourse(
            "00000000-0000-0000-0000-000000000000",
            "https://echo360.org",
            alternative_feed_only=True,
        )
        course.set_driver(mock.Mock())
        course._get_course_data = mock.Mock(return_value={"data": []})
        with mock.patch("echo360.course.EchoCloudVideos") as videos_cls:
            videos_cls.return_value = mock.Mock()
            course.get_videos()
        _, kwargs = videos_cls.call_args
        self.assertTrue(kwargs["alternative_feed_only"])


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
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            selected = EchoCloudVideo._select_feeds(
                ["https://x/hd1.mp4"], alternative_feed_only=True
            )
        self.assertEqual(selected, [("https://x/hd1.mp4", 1)])
        self.assertIn("Only one video feed found", stdout.getvalue())

    def test_alternative_feed_only_accepts_single_url_string(self):
        with redirect_stdout(io.StringIO()):
            selected = EchoCloudVideo._select_feeds(
                "https://x/hd1.mp4", alternative_feed_only=True
            )
        self.assertEqual(selected, [("https://x/hd1.mp4", 1)])

    def test_empty_url_list_selects_nothing(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds([], alternative_feed_only=True), []
        )


class DownloadFilenameTests(unittest.TestCase):
    def make_video(self, urls, alternative_feeds=False, alternative_feed_only=False):
        video = EchoCloudVideo.__new__(EchoCloudVideo)
        video._url = urls
        video._driver = FakeDriver()
        video.download_alternative_feeds = alternative_feeds
        video.alternative_feed_only = alternative_feed_only
        video.download_single = mock.Mock(return_value=True)
        return video

    def download_and_get_calls(self, video, filename="Lecture 1 [title]"):
        with tempfile.TemporaryDirectory() as output_dir:
            with redirect_stdout(io.StringIO()):
                result = video.download(output_dir, filename)
        self.assertTrue(result)
        return [
            (call.args[1], call.args[3])
            for call in video.download_single.call_args_list
        ]

    def test_default_downloads_first_feed_with_plain_filename(self):
        video = self.make_video(["https://x/hd1.mp4", "https://x/hd2.mp4"])
        self.assertEqual(
            self.download_and_get_calls(video),
            [("https://x/hd1.mp4", "Lecture 1 [title]")],
        )

    def test_alternative_feeds_downloads_both_with_numbered_filenames(self):
        video = self.make_video(
            ["https://x/hd1.mp4", "https://x/hd2.mp4"], alternative_feeds=True
        )
        self.assertEqual(
            self.download_and_get_calls(video),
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
            self.download_and_get_calls(video),
            [("https://x/hd2.mp4", "Lecture 1 [title]2")],
        )

    def test_alternative_feed_only_single_feed_falls_back_to_number_one(self):
        video = self.make_video(["https://x/hd1.mp4"], alternative_feed_only=True)
        self.assertEqual(
            self.download_and_get_calls(video),
            [("https://x/hd1.mp4", "Lecture 1 [title]1")],
        )
