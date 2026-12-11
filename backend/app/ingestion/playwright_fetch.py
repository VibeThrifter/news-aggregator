"""Playwright-based article fetching for JavaScript-rendered pages."""

from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from structlog.stdlib import BoundLogger

from backend.app.core.logging import get_logger

# Lazy import to avoid startup overhead when not used
_playwright_module = None
_stealth_module = None


def _get_playwright():
    global _playwright_module
    if _playwright_module is None:
        from playwright.async_api import async_playwright
        _playwright_module = async_playwright
    return _playwright_module


def _get_stealth():
    global _stealth_module
    if _stealth_module is None:
        from playwright_stealth import stealth_async
        _stealth_module = stealth_async
    return _stealth_module


PRIVACY_GATE_HOST = "myprivacy.dpgmedia.nl"

# Images, fonts and media, recognised by file name. A route on every request ("**/*") makes each
# request of the page wait for this process's event loop, which is busy during a poll: a DPG article
# took 15-24 s instead of 6-9 s, and in the backend ~45 s
STATIC_FILES = re.compile(
    r"\.(png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|otf|mp4|webm|m3u8)(\?|$)", re.IGNORECASE
)


class PlaywrightFetchError(Exception):
    """Raised when Playwright fails to fetch article content."""


class PlaywrightBrowserPool:
    """Manages a pool of browser contexts for efficient page fetching."""

    def __init__(self, max_contexts: int = 3):
        self._browser = None
        self._playwright = None
        self._lock = asyncio.Lock()
        self._max_contexts = max_contexts
        # A poll fetches from every Playwright source at once; with all those pages loading side by
        # side they missed their timeout and DPG served its privacy gate instead of the article
        self._slots = asyncio.Semaphore(max_contexts)
        self._logger = get_logger(__name__)

    async def _ensure_browser(self) -> None:
        """Ensure browser is running, start if needed."""
        if self._browser is None or not self._browser.is_connected():
            async with self._lock:
                if self._browser is None or not self._browser.is_connected():
                    self._logger.info("playwright_browser_starting")
                    # Every start runs a node driver that lives until it is stopped. With the
                    # browser gone from the cache every fetch failed to launch and left its driver:
                    # 2,523 by 2026-10-20, and the Mac could not start a process anymore
                    await self._stop_playwright()
                    playwright_fn = _get_playwright()
                    self._playwright = await playwright_fn().start()
                    try:
                        self._browser = await self._playwright.chromium.launch(
                            headless=True,
                            args=[
                                "--disable-dev-shm-usage",
                                "--no-sandbox",
                                "--disable-setuid-sandbox",
                                "--disable-gpu",
                            ],
                        )
                    except Exception:
                        await self._stop_playwright()
                        raise
                    self._logger.info("playwright_browser_started")

    async def _stop_playwright(self) -> None:
        """Stop the driver of a browser that is gone or never started."""
        self._browser = None
        if self._playwright:
            playwright, self._playwright = self._playwright, None
            try:
                await playwright.stop()
            except Exception as exc:
                self._logger.warning("playwright_stop_failed", error=str(exc))

    @asynccontextmanager
    async def get_context(self, *, own_user_agent: bool = False) -> AsyncIterator:
        """Get a browser context for fetching pages; at most `max_contexts` are open at a time.

        ``own_user_agent`` keeps the browser's own user agent: api.politie.nl (Akamai) refuses the
        fixed Chrome 120 one, which does not match the engine (Story 14.39)."""
        async with self._slots:
            await self._ensure_browser()

            options = {"viewport": {"width": 1280, "height": 800}, "java_script_enabled": True}
            if not own_user_agent:
                options["user_agent"] = (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, "
                    "like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )
            context = await self._browser.new_context(**options)

            try:
                yield context
            finally:
                await context.close()

    async def close(self) -> None:
        """Close browser and cleanup resources."""
        try:
            if self._browser:
                self._logger.info("playwright_browser_closing")
                await self._browser.close()
        finally:  # a browser that fails to close still leaves its driver
            await self._stop_playwright()


# Global browser pool instance
_browser_pool: Optional[PlaywrightBrowserPool] = None


def get_browser_pool() -> PlaywrightBrowserPool:
    """Get or create the global browser pool."""
    global _browser_pool
    if _browser_pool is None:
        _browser_pool = PlaywrightBrowserPool()
    return _browser_pool


async def close_browser_pool() -> None:
    """Close the global browser pool. Call on application shutdown."""
    global _browser_pool
    if _browser_pool:
        await _browser_pool.close()
        _browser_pool = None


def _get_dpg_homepage(url: str) -> Optional[str]:
    """
    Get the homepage URL for DPG Media sites.
    DPG sites require accepting cookies on the homepage first to avoid
    the privacy gate redirect issue.
    """
    dpg_domains = [
        "nu.nl",
        "ad.nl",
        "volkskrant.nl",
        "parool.nl",
        "trouw.nl",
        # The regional newspapers and Tweakers (2026-12-11, feeds/regional.py, feeds/national.py)
        "gelderlander.nl",
        "bd.nl",
        "tubantia.nl",
        "pzc.nl",
        "tweakers.net",
    ]
    from urllib.parse import urlparse
    host = urlparse(url).netloc.lower()
    for domain in dpg_domains:
        # The host itself or a subdomain: "ad.nl" is also the end of noordhollandsdagblad.nl
        if host == domain or host.endswith("." + domain):
            return f"https://www.{domain}/"
    return None


async def fetch_with_playwright(
    url: str,
    *,
    timeout_ms: int = 30000,
    wait_for_selector: Optional[str] = None,
    stealth: bool = True,
    logger: Optional[BoundLogger] = None,
) -> str:
    """
    Fetch article HTML using Playwright for JavaScript-rendered pages.

    Args:
        url: The article URL to fetch
        timeout_ms: Page load timeout in milliseconds (default 30s)
        wait_for_selector: Optional CSS selector to wait for before extracting content
        stealth: Hide the headless browser with playwright-stealth (off where it breaks the site)
        logger: Optional structured logger

    Returns:
        The rendered HTML content of the page

    Raises:
        PlaywrightFetchError: When fetching fails
    """
    log = (logger or get_logger(__name__)).bind(url=url)
    pool = get_browser_pool()

    try:
        async with pool.get_context() as context:
            page = await context.new_page()

            # Apply stealth to reduce bot detection
            if stealth:
                stealth_async = _get_stealth()
                await stealth_async(page)

            # Block images, fonts and media for faster loading (keep stylesheets for consent forms)
            await page.route(STATIC_FILES, lambda route: route.abort())

            # For DPG Media sites, accept cookies on homepage first
            # This avoids the privacy gate redirect that can return wrong articles
            dpg_homepage = _get_dpg_homepage(url)
            if dpg_homepage:
                log.debug("playwright_dpg_homepage_first", homepage=dpg_homepage)
                try:
                    await page.goto(dpg_homepage, wait_until="networkidle", timeout=timeout_ms)
                    await asyncio.sleep(1)

                    # Accept cookies on homepage
                    consent_button = await page.query_selector(
                        'button:has-text("Akkoord"), '
                        'button:has-text("Accept"), '
                        'button:has-text("Accepteer"), '
                        '[data-testid="uc-accept-all-button"]'
                    )
                    if consent_button:
                        log.debug("playwright_clicking_consent_on_homepage")
                        await consent_button.click()
                        await asyncio.sleep(2)
                except Exception as e:
                    log.warning("playwright_homepage_consent_failed", error=str(e))
                    # Continue anyway, might work without homepage consent

            log.debug("playwright_navigating", timeout_ms=timeout_ms)

            try:
                await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            except Exception as nav_error:
                log.warning("playwright_navigation_timeout", error=str(nav_error))
                # Try to continue anyway, page might have partially loaded

            # DPG's privacy gate sends the browser back to the article by itself; on a busy machine
            # the page can still be on the gate, and then its HTML is the gate's, not the article's
            if PRIVACY_GATE_HOST in page.url:
                try:
                    await page.wait_for_url(
                        lambda current: PRIVACY_GATE_HOST not in current, timeout=timeout_ms
                    )
                except Exception as gate_error:
                    raise PlaywrightFetchError(
                        f"Still on the DPG privacy gate: {gate_error}"
                    ) from gate_error

            # Wait a moment for any remaining JS to render
            await asyncio.sleep(1)

            # For non-DPG sites, still try to handle consent dialogs
            if not dpg_homepage:
                try:
                    # Try various consent button selectors
                    consent_button = await page.query_selector(
                        'button:has-text("Akkoord"), '
                        'button:has-text("Accept"), '
                        'button:has-text("Accepteer"), '
                        'button:has-text("Toestaan"), '
                        'div:has-text("Toestaan"), '
                        '[data-testid="uc-accept-all-button"]'
                    )
                    if consent_button:
                        log.debug("playwright_clicking_consent")
                        await consent_button.click()
                        await asyncio.sleep(2)
                except Exception as e:
                    log.debug("playwright_consent_error", error=str(e))
                    pass  # No consent dialog or click failed, continue

            # Wait for content if selector specified
            if wait_for_selector:
                try:
                    await page.wait_for_selector(wait_for_selector, timeout=10000)
                except Exception:
                    log.debug("playwright_selector_timeout", selector=wait_for_selector)

            # Give JavaScript a moment to render
            await asyncio.sleep(1)

            # Get the rendered HTML
            html = await page.content()

            log.info(
                "playwright_fetch_complete",
                html_length=len(html),
            )

            return html

    except Exception as exc:
        log.error("playwright_fetch_failed", error=str(exc))
        raise PlaywrightFetchError(f"Failed to fetch {url} with Playwright: {exc}") from exc


__all__ = [
    "fetch_with_playwright",
    "PlaywrightFetchError",
    "get_browser_pool",
    "close_browser_pool",
]
