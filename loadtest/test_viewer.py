import collections
import http.server
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path


class ViewerIntegrationTest(unittest.TestCase):
    def test_multiple_viewers_download_media_segments(self):
        requests = collections.Counter()
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests[self.path] += 1
                bodies = {
                    "/live/index.m3u8": b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nstream_0.m3u8\n",
                    "/live/stream_0.m3u8": b"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXT-X-MEDIA-SEQUENCE:5\n#EXTINF:2,\nseg.ts\n",
                    "/live/seg.ts": b"video data",
                }
                self.send_response(200 if self.path in bodies else 404)
                self.end_headers()
                self.wfile.write(bodies.get(self.path, b""))
            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("viewer.py")),
                                    "--count", "3", "--base", f"http://127.0.0.1:{server.server_port}"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 5
            while requests['/live/seg.ts'] < 3 and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(requests['/live/index.m3u8'], 3)
            self.assertGreaterEqual(requests['/live/stream_0.m3u8'], 3)
            self.assertEqual(requests['/live/seg.ts'], 3)
        finally:
            process.kill()
            process.wait()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
