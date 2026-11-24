import os
import tempfile
import unittest

import helpers  # noqa: F401  (sets sys.path / ffmpeg env)
from helpers import make_chunk
import video


class PureHelpers(unittest.TestCase):
    def test_keys(self):
        k = video.chunk_key("u1", "s1", 7)
        self.assertEqual(k, "raw/u1/s1/chunk_00007.mp4")
        self.assertEqual(video.parse_chunk_key(k), ("u1", "s1", 7))
        self.assertIsNone(video.parse_chunk_key("raw/u1/s1/other.mp4"))
        self.assertIsNone(video.parse_chunk_key("final/u1/s1/video.mp4"))

    def test_gaps(self):
        self.assertEqual(video.compute_gaps([1, 2, 4], None), [3])
        self.assertEqual(video.compute_gaps([1, 2], 4), [3, 4])
        self.assertEqual(video.compute_gaps([], 2), [1, 2])
        self.assertEqual(video.compute_gaps([1, 2, 3], 3), [])

    def test_complete(self):
        self.assertTrue(video.is_complete({1, 2, 3}, 3))
        self.assertFalse(video.is_complete({1, 3}, 3))
        self.assertFalse(video.is_complete({1, 2}, None))

    def test_parse_probe(self):
        sample = (
            "  Duration: 00:00:10.03, start: 0.000000, bitrate: 17000 kb/s\n"
            "  Stream #0:0[0x1](eng): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709), "
            "1920x1080, 16900 kb/s, 30 fps\n"
            "      Side data:\n        displaymatrix: rotation of -90.00 degrees\n"
            "  Stream #0:1[0x2](eng): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 96 kb/s\n"
        )
        info = video.parse_probe(sample)
        self.assertEqual((info["vcodec"], info["width"], info["height"]), ("h264", 1920, 1080))
        self.assertEqual(info["rotation"], -90.0)
        self.assertEqual((info["acodec"], info["arate"], info["alayout"]), ("aac", 48000, "stereo"))
        self.assertAlmostEqual(info["duration"], 10.03)
        self.assertIsNone(video.parse_probe("Invalid data found when processing input"))


class RealFfmpegMerge(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def _p(self, name):
        return os.path.join(self.dir, name)

    def test_same_format_concat_copy(self):
        paths = [make_chunk(self._p(f"c{i}.mp4")) for i in range(3)]
        out = self._p("out.mp4")
        r = video.merge_chunks(paths, out, self.dir)
        self.assertFalse(r["reencoded"])
        self.assertEqual(r["merged"], [0, 1, 2])
        self.assertAlmostEqual(video.probe(out)["duration"], 6.0, delta=0.3)

    def test_mixed_formats_reencoded(self):
        paths = [make_chunk(self._p("a.mp4"), size="640x360"),
                 make_chunk(self._p("b.mp4"), size="320x240"),
                 make_chunk(self._p("c.mp4"), audio=False)]
        out = self._p("out.mp4")
        r = video.merge_chunks(paths, out, self.dir)
        self.assertTrue(r["reencoded"])
        info = video.probe(out)
        self.assertEqual((info["width"], info["height"]), (720, 1280))
        self.assertEqual(info["acodec"], "aac")
        self.assertAlmostEqual(info["duration"], 6.0, delta=0.5)

    def test_corrupt_chunk_skipped(self):
        good = [make_chunk(self._p("a.mp4")), make_chunk(self._p("c.mp4"))]
        bad = self._p("b.mp4")
        with open(bad, "wb") as f:
            f.write(b"\x00" * 5000)  # e.g. truncated file
        out = self._p("out.mp4")
        r = video.merge_chunks([good[0], bad, good[1]], out, self.dir)
        self.assertEqual(r["corrupt"], [1])
        self.assertEqual(r["merged"], [0, 2])
        self.assertAlmostEqual(video.probe(out)["duration"], 4.0, delta=0.3)

    def test_nothing_playable_raises(self):
        bad = self._p("x.mp4")
        with open(bad, "wb") as f:
            f.write(b"junk")
        with self.assertRaises(RuntimeError):
            video.merge_chunks([bad], self._p("out.mp4"), self.dir)


if __name__ == "__main__":
    unittest.main()
