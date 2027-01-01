import unittest
from test_alternative_feed_only import (
    CaptureStream,
    RecordingDownloadSingle,
    download_and_get_calls,
    make_cloud_video,
    make_video_json,
    parse_cli,
)

from echo360.videos import EchoCloudVideo


class GenericFeedTests(unittest.TestCase):
    def test_select_arbitrary_feeds(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds(["a", "b", "c"], feeds=(2, 3)),
            [("b", 2), ("c", 3)],
        )

    def test_all_feeds(self):
        self.assertEqual(
            EchoCloudVideo._select_feeds(["a", "b", "c"], feeds="all"),
            [("a", 1), ("b", 2), ("c", 3)],
        )

    def test_legacy_alias_selects_only_first_two(self):
        self.assertEqual(parse_cli("-a")[13], (1, 2))
        self.assertEqual(
            EchoCloudVideo._select_feeds(["a", "b", "c"], feeds=(1, 2)),
            [("a", 1), ("b", 2)],
        )

    def test_generic_cli_options(self):
        self.assertEqual(parse_cli("--feeds", "2")[13], (2,))
        self.assertEqual(parse_cli("--feeds", "1,2")[13], (1, 2))
        self.assertEqual(parse_cli("--feeds", "all")[13], "all")
        self.assertEqual(parse_cli("--feeds", "3,1,3")[13], (1, 3))

    def test_invalid_feed_numbers(self):
        for value in ("0", "-1", "1,", "", "1,all", "other"):
            with CaptureStream("stderr"):
                with self.assertRaises(SystemExit) as ctx:
                    parse_cli("--feeds", value)
            self.assertEqual(ctx.exception.code, 2)

    def test_discovery_independent(self):
        for feeds in (None, (1, 2), (2,), "all"):
            video = make_cloud_video(
                video_json=make_video_json(["a"], ["b"]), feeds=feeds
            )
            self.assertEqual(
                video._loop_find_m3u8_url("https://example.invalid/lesson"),
                ["a", "b"],
            )

    def test_requested_indices_keep_filenames(self):
        video = make_cloud_video(feeds=parse_cli("--feeds", "1,3")[13])
        video._url = ["a", "b", "c"]
        video.download_single = RecordingDownloadSingle()
        self.assertEqual(
            download_and_get_calls(self, video, filename="Synthetic"),
            [("a", "Synthetic1"), ("c", "Synthetic3")],
        )

    def test_missing_feed_is_reported(self):
        with CaptureStream("stdout") as stdout:
            self.assertEqual(
                EchoCloudVideo._select_feeds(["a", "b"], feeds=(3,)), []
            )
        self.assertIn("Video feeds not available: [3]", stdout.getvalue())
