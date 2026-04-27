# ============================================================
# proxy_manager.py — Proxy rotation for high-volume runs
#
# Manages a pool of proxies with health tracking.
# Works with both the fast scraper (requests) and browser.
#
# Proxy format in proxies.txt (one per line):
#   http://user:pass@ip:port
#   socks5://ip:port
#   http://ip:port
# ============================================================
import random
import time
from dataclasses import dataclass, field
from typing import Optional

import requests

from utils.logger import get_logger

logger = get_logger()

PROXY_FILE = "proxies.txt"
TEST_URL = "https://httpbin.org/ip"


@dataclass
class ProxyRecord:
    address: str
    failures: int = 0
    successes: int = 0
    last_used: float = 0.0
    banned: bool = False

    @property
    def success_rate(self) -> float:
        total = self.failures + self.successes
        if total == 0:
            return 1.0
        return self.successes / total

    def __str__(self):
        return (
            f"{self.address[:40]:40s} | "
            f"OK:{self.successes} FAIL:{self.failures} | "
            f"Rate:{self.success_rate:.0%} | "
            f"{'BANNED' if self.banned else 'active'}"
        )


class ProxyManager:
    """
    Maintains a pool of proxies with automatic health tracking.
    Proxies with high failure rates are deprioritized.
    Proxies that hit ban thresholds are removed from rotation.
    """

    MAX_FAILURES = 5        # ban proxy after this many consecutive failures
    COOLDOWN_SECONDS = 120  # wait before reusing same proxy

    def __init__(self, proxy_file: str = PROXY_FILE):
        self.proxy_file = proxy_file
        self.pool: list[ProxyRecord] = []
        self._load()

    def _load(self):
        """Load proxy list from file."""
        if not __import__("os").path.exists(self.proxy_file):
            logger.warning(f"[ProxyManager] {self.proxy_file} not found. Running without proxy.")
            return

        with open(self.proxy_file, "r") as f:
            lines = [l.strip() for l in f if l.strip() and not l.startswith("#")]

        self.pool = [ProxyRecord(address=line) for line in lines]
        logger.info(f"[ProxyManager] Loaded {len(self.pool)} proxies")

    def available(self) -> bool:
        return bool(self.pool)

    def get_proxy(self) -> Optional[str]:
        """
        Return next best proxy address.
        Prioritizes: not banned → high success rate → not recently used.
        """
        if not self.pool:
            return None

        now = time.time()
        candidates = [
            p for p in self.pool
            if not p.banned and (now - p.last_used) > self.COOLDOWN_SECONDS
        ]

        if not candidates:
            # All proxies in cooldown — take the oldest used one
            active = [p for p in self.pool if not p.banned]
            if not active:
                logger.error("[ProxyManager] All proxies banned!")
                return None
            candidates = sorted(active, key=lambda p: p.last_used)

        # Pick best success rate with some randomness
        candidates.sort(key=lambda p: p.success_rate, reverse=True)
        # Weighted random from top half
        top = candidates[:max(1, len(candidates) // 2)]
        chosen = random.choice(top)
        chosen.last_used = now
        return chosen.address

    def report_success(self, proxy: str):
        record = self._find(proxy)
        if record:
            record.successes += 1
            record.failures = max(0, record.failures - 1)  # forgive past failures

    def report_failure(self, proxy: str):
        record = self._find(proxy)
        if record:
            record.failures += 1
            if record.failures >= self.MAX_FAILURES:
                record.banned = True
                logger.warning(f"[ProxyManager] Proxy banned (too many failures): {proxy[:40]}")

    def report_captcha(self, proxy: str):
        """CAPTCHA often means IP is flagged — penalize harder."""
        record = self._find(proxy)
        if record:
            record.failures += 2
            if record.failures >= self.MAX_FAILURES:
                record.banned = True
                logger.warning(f"[ProxyManager] Proxy banned (CAPTCHA): {proxy[:40]}")

    def _find(self, address: str) -> Optional[ProxyRecord]:
        for p in self.pool:
            if p.address == address:
                return p
        return None

    def test_all(self) -> dict:
        """Test all proxies against httpbin — run before starting pipeline."""
        results = {"ok": [], "failed": []}
        logger.info(f"[ProxyManager] Testing {len(self.pool)} proxies...")

        for record in self.pool:
            try:
                resp = requests.get(
                    TEST_URL,
                    proxies={"http": record.address, "https": record.address},
                    timeout=10,
                )
                if resp.status_code == 200:
                    results["ok"].append(record.address)
                    record.successes += 1
                    logger.info(f"  ✓ {record.address[:50]}")
                else:
                    results["failed"].append(record.address)
                    record.failures += 1
                    logger.warning(f"  ✗ {record.address[:50]} (HTTP {resp.status_code})")
            except Exception as e:
                results["failed"].append(record.address)
                record.failures += 1
                logger.warning(f"  ✗ {record.address[:50]} ({str(e)[:40]})")
            time.sleep(0.5)

        logger.info(f"[ProxyManager] OK: {len(results['ok'])} | Failed: {len(results['failed'])}")
        return results

    def status(self):
        """Print status of all proxies."""
        logger.info(f"[ProxyManager] Pool status ({len(self.pool)} proxies):")
        for p in self.pool:
            logger.info(f"  {p}")


# ── proxies.txt template (create this file yourself) ──────────
PROXIES_TEMPLATE = """# proxies.txt — one proxy per line
# Format: http://user:pass@ip:port  OR  http://ip:port  OR  socks5://ip:port
# 
# Recommended sources (paid but cheap):
#   - webshare.io         (residential, $2-5/GB)
#   - proxyscrape.com     (datacenter, free tier available)
#   - brightdata.com      (residential, enterprise)
#
# For UAE/ME targeting, use proxies with ME region IPs.
# For US targeting, use US residential proxies.
#
# Example:
# http://user123:pass456@proxy.webshare.io:8080
# http://45.12.34.56:8080
"""

if not __import__("os").path.exists(PROXY_FILE):
    with open(PROXY_FILE, "w") as f:
        f.write(PROXIES_TEMPLATE)
