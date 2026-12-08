"""Best-effort HTTP notifications for durable pipeline progress."""
import sys
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

TIMEOUT_SECONDS = 5
PROGRESS_INTERVAL_SECONDS = 60


def _warn(reason: str) -> None:
    print(f"Heartbeat warning: {reason}", file=sys.stderr, flush=True)


def ping(url: str, suffix: str = "", message: str = "") -> None:
    if not url:
        return
    try:
        endpoint = urlsplit(url)
        if suffix:
            endpoint = endpoint._replace(path=endpoint.path.rstrip("/") + suffix)
        body = message.encode("utf-8")[:1024].decode("utf-8", errors="ignore").encode("utf-8")
        request = Request(endpoint.geturl(), data=body, method="POST",
                          headers={"Content-Type": "text/plain; charset=utf-8"})
        with urlopen(request, timeout=TIMEOUT_SECONDS):
            pass
    except Exception as error:
        # Exception text can contain the secret ping URL.
        _warn(type(error).__name__)


class Heartbeat:
    def __init__(self, url: str) -> None:
        self.url = url
        self._next_progress_at = float("-inf")
        self._progress_worker: Thread | None = None

    def progress(self, next_index: int, total: int) -> None:
        if not self.url:
            return
        now = monotonic()
        if now < self._next_progress_at or (
                self._progress_worker is not None and self._progress_worker.is_alive()):
            return
        # Throttle attempts even during an outage and keep network I/O off the crawler.
        self._next_progress_at = now + PROGRESS_INTERVAL_SECONDS
        self._progress_worker = self._start(ping, self.url, "", f"next_index={next_index}/{total}")

    def finish(self, suffix: str, message: str) -> None:
        if not self.url:
            return

        def send_last() -> None:
            # Send the terminal status after any in-flight progress ping.
            if self._progress_worker is not None:
                self._progress_worker.join()
            ping(self.url, suffix, message)

        worker = self._start(send_last)
        if worker is not None:
            worker.join(TIMEOUT_SECONDS)
            if worker.is_alive():
                _warn("terminal notification timed out")

    @staticmethod
    def _start(target, *args) -> Thread | None:
        try:
            worker = Thread(target=target, args=args, daemon=True)
            worker.start()
            return worker
        except RuntimeError as error:
            _warn(type(error).__name__)
            return None
