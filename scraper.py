# ============================================================
# scraper.py — Website data extraction
# Visits each URL and extracts raw data for enrichment
# ============================================================
import time
import random
from typing import Optional
from urllib.parse import urlparse

from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.common.exceptions import (
    TimeoutException, WebDriverException, NoSuchElementException
)
from bs4 import BeautifulSoup

from utils.logger import get_logger
from utils.email_extractor import (
    extract_emails_from_html,
    extract_contact_page_url,
    best_email,
)
from config import PAGE_LOAD_TIMEOUT, CONTACT_PAGE_TIMEOUT, MIN_DELAY_BETWEEN_PAGES, MAX_DELAY_BETWEEN_PAGES

logger = get_logger()


class PageData:
    """Raw data container for a single scraped page."""
    __slots__ = [
        "url", "domain", "title", "html",
        "emails", "best_email", "contact_page_url",
        "status", "error",
    ]

    def __init__(self):
        self.url = ""
        self.domain = ""
        self.title = ""
        self.html = ""
        self.emails = []
        self.best_email = None
        self.contact_page_url = None
        self.status = "pending"  # pending | ok | failed | captcha | timeout
        self.error = None

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "domain": self.domain,
            "title": self.title,
            "emails": self.emails,
            "best_email": self.best_email,
            "status": self.status,
        }


class WebScraper:
    """
    Visits URLs and extracts raw page data.
    Handles: timeouts, redirects, captchas, contact page fallback.
    """

    def __init__(self, driver):
        self.driver = driver
        self._pages_scraped = 0

    def _human_delay(self):
        time.sleep(random.uniform(MIN_DELAY_BETWEEN_PAGES, MAX_DELAY_BETWEEN_PAGES))

    def _wait_for_load(self, timeout: int = PAGE_LOAD_TIMEOUT):
        """Wait for page to reach a stable state."""
        try:
            WebDriverWait(self.driver, timeout).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
        except TimeoutException:
            pass  # partial load is fine — we still extract what we can

    def _is_captcha_page(self, html: str) -> bool:
        indicators = [
            "captcha", "are you a human", "prove you're not a robot",
            "access denied", "403 forbidden", "cloudflare", "ddos-guard",
            "please enable cookies", "checking your browser",
        ]
        lower = html.lower()
        return sum(1 for i in indicators if i in lower) >= 2

    def _is_useful_page(self, html: str) -> bool:
        """Very basic check — does the page have enough text content?"""
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(separator=" ")
        return len(text.strip()) > 200

    def scrape_url(self, url: str, try_contact_page: bool = True) -> PageData:
        """
        Scrape a single URL. Optionally also visits contact page.
        Returns PageData object with all extracted raw data.
        """
        data = PageData()
        data.url = url
        data.domain = urlparse(url).netloc.replace("www.", "")

        try:
            logger.info(f"[Scraper] → {url}")
            self.driver.get(url)
            self._wait_for_load()

            html = self.driver.page_source
            data.html = html

            # Captcha detection
            if self._is_captcha_page(html):
                logger.warning(f"[Scraper] CAPTCHA/block at: {url}")
                data.status = "captcha"
                return data

            if not self._is_useful_page(html):
                logger.warning(f"[Scraper] Page too thin: {url}")
                data.status = "failed"
                return data

            # Page title
            try:
                data.title = self.driver.title.strip()
            except Exception:
                soup = BeautifulSoup(html, "html.parser")
                title_tag = soup.find("title")
                data.title = title_tag.get_text() if title_tag else data.domain

            # Email extraction from homepage
            emails = extract_emails_from_html(html)
            data.emails.extend(emails)

            # Try contact page if no emails found on homepage
            if try_contact_page and not emails:
                contact_url = extract_contact_page_url(html, url)
                if contact_url and contact_url != url:
                    data.contact_page_url = contact_url
                    contact_html = self._safe_get_html(contact_url)
                    if contact_html:
                        contact_emails = extract_emails_from_html(contact_html)
                        data.emails.extend(contact_emails)

            # Dedupe emails
            data.emails = list(set(data.emails))
            data.best_email = best_email(data.emails)

            data.status = "ok"
            self._pages_scraped += 1

        except TimeoutException:
            logger.warning(f"[Scraper] Timeout: {url}")
            data.status = "timeout"
            data.error = "timeout"

        except WebDriverException as e:
            err_msg = str(e)[:100]
            logger.error(f"[Scraper] WebDriver error at {url}: {err_msg}")
            data.status = "failed"
            data.error = err_msg

        except Exception as e:
            logger.error(f"[Scraper] Unexpected error at {url}: {e}")
            data.status = "failed"
            data.error = str(e)[:100]

        finally:
            self._human_delay()

        return data

    def _safe_get_html(self, url: str) -> Optional[str]:
        """Fetch HTML for a secondary page (contact page) — best effort."""
        try:
            self.driver.get(url)
            time.sleep(random.uniform(1.5, 3.0))
            WebDriverWait(self.driver, CONTACT_PAGE_TIMEOUT).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
            return self.driver.page_source
        except Exception as e:
            logger.warning(f"[Scraper] Contact page failed: {url} — {e}")
            return None

    def scrape_batch(self, urls: list[str]) -> list[PageData]:
        """
        Scrape a batch of URLs. Adds occasional longer pauses
        every N pages to mimic human browsing patterns.
        """
        results = []
        total = len(urls)

        for i, url in enumerate(urls):
            logger.info(f"[Scraper] Progress: {i+1}/{total}")
            data = self.scrape_url(url)
            results.append(data)

            # Every 15 pages: longer rest
            if (i + 1) % 15 == 0:
                pause = random.uniform(20, 40)
                logger.info(f"[Scraper] Extended break: {pause:.0f}s")
                time.sleep(pause)

        logger.info(f"[Scraper] Batch complete. OK: {sum(1 for r in results if r.status == 'ok')}/{total}")
        return results
