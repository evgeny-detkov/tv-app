"""One Windows process that watches the live HLS playlist like a viewer.

Start many copies to load the server. Each copy downloads only segments
it has not seen yet, then stays on the live edge.
"""

import argparse
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin


def parse_playlist(text: str) -> tuple[int, float, list[str]]:
    sequence = 0
    target = 4.0
    segments = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            sequence = int(line.split(":", 1)[1])
        elif line.startswith("#EXT-X-TARGETDURATION:"):
            target = float(line.split(":", 1)[1])
        elif line and not line.startswith("#"):
            segments.append(line)
    return sequence, target, segments


def fetch(url: str, timeout: float) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "TvAppLoadViewer/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read()
        final = response.geturl()
    return payload, final


def watch(base: str, viewer_id: int, timeout: float, stop: threading.Event) -> None:
    playlist_url = base.rstrip("/") + "/live/index.m3u8"
    seen = -1
    total = 0
    window_bytes = 0
    window_started = time.monotonic()
    print(f"viewer {viewer_id} слушает {playlist_url}", flush=True)
    while not stop.is_set():
        try:
            body, final_url = fetch(playlist_url, timeout)
            text = body.decode("utf-8", errors="replace")
            if "#EXT-X-STREAM-INF:" in text:
                lines = text.splitlines()
                variant = next((lines[i + 1].strip() for i, line in enumerate(lines[:-1])
                                if line.strip().startswith("#EXT-X-STREAM-INF:")
                                and lines[i + 1].strip() and not lines[i + 1].strip().startswith("#")), None)
                if not variant:
                    raise ValueError("master-плейлист не содержит ссылки на поток")
                playlist_url = urljoin(final_url, variant)
                continue
            if not text.lstrip().startswith("#EXTM3U"):
                raise ValueError("сервер вернул некорректный HLS-плейлист")
            sequence, target, segments = parse_playlist(text)
            if segments and seen >= 0 and sequence + len(segments) - 1 < seen:
                seen = -1
            begin = sequence
            if seen < 0 and segments:
                begin = sequence + len(segments) - 1
            for index, name in enumerate(segments):
                number = sequence + index
                if number < begin or number <= seen:
                    continue
                segment_url = urljoin(final_url, name)
                payload, _ = fetch(segment_url, timeout)
                total += len(payload)
                window_bytes += len(payload)
                seen = number
            elapsed = time.monotonic() - window_started
            if elapsed >= 5:
                mbps = (window_bytes * 8) / elapsed / 1_000_000
                print(
                    f"viewer {viewer_id}  {mbps:.2f} Мбит/с  принято {total / 1_000_000:.1f} МБ  сегмент {seen}",
                    flush=True,
                )
                window_bytes = 0
                window_started = time.monotonic()
            stop.wait(max(1.0, target / 2))
        except urllib.error.HTTPError as error:
            print(f"viewer {viewer_id}  HTTP {error.code}", flush=True)
            stop.wait(3)
        except Exception as error:
            print(f"viewer {viewer_id}  {error}", flush=True)
            stop.wait(3)


def main() -> None:
    parser = argparse.ArgumentParser(description="Слушает эфир TV App как один зритель")
    parser.add_argument("--base", default="http://localhost:8073")
    parser.add_argument("--id", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--count", type=int, default=1, help="количество зрителей")
    args = parser.parse_args()
    if args.count < 1 or args.timeout <= 0:
        parser.error("--count и --timeout должны быть больше нуля")
    stop = threading.Event()
    threads = [threading.Thread(target=watch, args=(args.base, args.id + i, args.timeout, stop), daemon=True)
               for i in range(args.count)]
    try:
        for thread in threads:
            thread.start()
        while any(thread.is_alive() for thread in threads):
            stop.wait(0.5)
    except KeyboardInterrupt:
        print("\nОстановка зрителей...", flush=True)
    finally:
        stop.set()
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=args.timeout + 1)


if __name__ == "__main__":
    sys.exit(main() or 0)
