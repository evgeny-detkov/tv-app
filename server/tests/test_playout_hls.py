import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app import playout


class PlayoutHlsTest(unittest.TestCase):
    def test_standby_produces_single_medium_quality_stream(self):
        ffmpeg = os.environ.get("TEST_FFMPEG") or shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg is not installed")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(playout, "HLS_DIR", output):
                command = playout._slate_command(1)
            command[0] = ffmpeg
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and process.poll() is None:
                    if (output / "index.m3u8").exists() and (output / "stream_0.m3u8").exists():
                        break
                    time.sleep(0.2)
                self.assertIsNone(process.poll(), "FFmpeg exited before producing the HLS playlists")
                self.assertTrue((output / "index.m3u8").exists())
                manifest = (output / "index.m3u8").read_text()
                self.assertEqual(manifest.count("#EXT-X-STREAM-INF"), 1)
                self.assertIn("RESOLUTION=960x540", manifest)
                self.assertTrue((output / "stream_0.m3u8").exists())
            finally:
                process.terminate()
                process.wait(timeout=10)
