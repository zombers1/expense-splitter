"""Short-lived authentication counters for the single-worker web service."""
from collections import OrderedDict
from hashlib import sha256
from ipaddress import ip_address
from math import ceil
import os
from threading import Lock
from time import monotonic

from starlette.requests import Request


class AttemptLimit:
    def __init__(self, maximum, seconds):
        self.maximum = maximum
        self.seconds = seconds
        self.windows = OrderedDict()
        self.lock = Lock()

    def reserve(self, key):
        """Count an attempt, or return how many seconds until another is allowed."""
        with self.lock:
            now = monotonic()
            while self.windows:
                oldest_end, _ = next(iter(self.windows.values()))
                if oldest_end > now:
                    break
                self.windows.popitem(last=False)

            if key not in self.windows and len(self.windows) >= 4096:
                return ceil(oldest_end - now)
            end, count = self.windows.get(key, (now + self.seconds, 0))
            if count >= self.maximum:
                return ceil(end - now)
            self.windows[key] = (end, count + 1)
            return 0

    def clear(self, key):
        with self.lock:
            self.windows.pop(key, None)


login_by_source = AttemptLimit(60, 300)
signup_by_source = AttemptLimit(20, 600)
login_by_account = AttemptLimit(8, 300)


def client_address(request: Request):
    # Render's public Cloudflare edge sets this header. Ignore it on other hosts.
    if os.getenv("RENDER") == "true":
        try:
            return str(ip_address(request.headers.get("cf-connecting-ip", "")))
        except ValueError:
            pass
    return request.client.host if request.client else "unknown"


def account_key(email):
    return sha256(email.strip().casefold().encode()).digest()


def wait_message(seconds):
    minutes = ceil(seconds / 60)
    return f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}."
