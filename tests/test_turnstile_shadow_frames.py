from __future__ import annotations

import pytest
from playwright.async_api import async_playwright
from playwright.sync_api import sync_playwright
from pypasser.browsers.playwright import AsyncPlaywrightAdapter, PlaywrightAdapter
from pypasser.captcha import turnstile


@pytest.mark.parametrize("mode", ["normal", "open", "closed"])
def test_sync_solver_uses_widget_frame_in_all_dom_modes(
    fixture_server_url: str, mode: str
) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(f"{fixture_server_url}/turnstile_frames.html?mode={mode}")

        if mode == "closed":
            assert page.locator("iframe[src*='challenges.cloudflare.com']").count() == 0
            assert any("challenges.cloudflare.com" in frame.url for frame in page.frames)

        result = turnstile.solve(page, attempts=1, timeout=2)
        assert result.is_solved is True
        assert result.response_token == "fixture-initial"
        browser.close()


@pytest.mark.parametrize("mode", ["normal", "open", "closed"])
async def test_async_solver_uses_widget_frame_in_all_dom_modes(
    fixture_server_url: str, mode: str
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.goto(f"{fixture_server_url}/turnstile_frames.html?mode={mode}")

        if mode == "closed":
            assert await page.locator(
                "iframe[src*='challenges.cloudflare.com']"
            ).count() == 0
            assert any("challenges.cloudflare.com" in frame.url for frame in page.frames)

        result = await turnstile.asolve(page, attempts=1, timeout=2)
        assert result.is_solved is True
        assert result.response_token == "fixture-initial"
        await browser.close()


def test_sync_find_frame_returns_none_when_no_match(fixture_server_url: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(f"{fixture_server_url}/turnstile_frames.html?mode=none")
        assert PlaywrightAdapter(page).find_frame("challenges.cloudflare.com") is None
        browser.close()


async def test_async_find_frame_returns_none_when_no_match(
    fixture_server_url: str,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.goto(f"{fixture_server_url}/turnstile_frames.html?mode=none")
        assert (
            await AsyncPlaywrightAdapter(page).find_frame("challenges.cloudflare.com")
            is None
        )
        await browser.close()


def test_sync_find_frame_skips_detached_frame_and_finds_replacement(
    fixture_server_url: str,
) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(f"{fixture_server_url}/turnstile_frames.html?mode=closed")
        adapter = PlaywrightAdapter(page)
        original = adapter.find_frame("challenges.cloudflare.com")
        assert original is not None

        page.evaluate("window.replaceWidget()")
        page.wait_for_timeout(250)
        replacement = adapter.find_frame("challenges.cloudflare.com")
        assert original.is_detached()
        assert replacement is not None
        assert replacement != original
        assert "marker=replacement" in replacement.url
        browser.close()


async def test_async_find_frame_skips_detached_frame_and_finds_replacement(
    fixture_server_url: str,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.goto(f"{fixture_server_url}/turnstile_frames.html?mode=closed")
        adapter = AsyncPlaywrightAdapter(page)
        original = await adapter.find_frame("challenges.cloudflare.com")
        assert original is not None

        await page.evaluate("window.replaceWidget()")
        await page.wait_for_timeout(250)
        replacement = await adapter.find_frame("challenges.cloudflare.com")
        assert original.is_detached()
        assert replacement is not None
        assert replacement != original
        assert "marker=replacement" in replacement.url
        await browser.close()


def test_sync_solver_with_closed_roots_outside_and_inside_frame(
    fixture_server_url: str,
) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(f"{fixture_server_url}/turnstile_frames.html?mode=closed&inner=closed")
            frame = PlaywrightAdapter(page).find_frame("challenges.cloudflare.com")
            assert frame is not None
            assert frame.locator("input[type='checkbox']").count() == 0
            result = turnstile.solve(page, attempts=1, timeout=2)
            assert result.is_solved
            assert result.response_token == "fixture-initial"
        finally:
            browser.close()


async def test_async_solver_with_closed_roots_outside_and_inside_frame(
    fixture_server_url: str,
) -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(
                f"{fixture_server_url}/turnstile_frames.html?mode=closed&inner=closed")
            frame = await AsyncPlaywrightAdapter(page).find_frame("challenges.cloudflare.com")
            assert frame is not None
            assert await frame.locator("input[type='checkbox']").count() == 0
            result = await turnstile.asolve(page, attempts=1, timeout=2)
            assert result.is_solved
            assert result.response_token == "fixture-initial"
        finally:
            await browser.close()
