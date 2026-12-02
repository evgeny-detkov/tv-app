import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import main


class LegacyHlsTests(unittest.TestCase):
    def test_previous_quality_urls_resolve_to_single_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / "stream_0.m3u8").write_text("#EXTM3U\n", encoding="utf-8")
            with patch.object(main, "HLS_DIR", output):
                for name in ("stream_0.m3u8", "stream_1.m3u8", "stream_2.m3u8"):
                    with self.subTest(name=name):
                        response = asyncio.run(main.live_file(name))
                        self.assertEqual(Path(response.path), output / "stream_0.m3u8")
