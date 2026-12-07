from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from playwright.async_api import async_playwright
from playwright.sync_api import sync_playwright
from pypasser.browsers.playwright import AsyncPlaywrightAdapter, PlaywrightAdapter
from pypasser.browsers.shadow import ashadow_action, shadow_action


@pytest.mark.parametrize("mode", ["normal", "open", "closed"])
@pytest.mark.parametrize("cross_origin", [False, True])
def test_sync_shadow_control(
    fixture_server_url: str, mode: str, cross_origin: bool,
) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--site-per-process"])
        try:
            page = browser.new_page()
            page.goto(f"{fixture_server_url}/shadow_controls.html?mode={mode}")
            if cross_origin:
                inner = page.locator("#frame").get_attribute("srcdoc")
                assert inner is not None
                page.route(
                    "http://widget.test/control",
                    lambda route: route.fulfill(content_type="text/html", body=inner))
                with page.expect_event(
                    "framenavigated", predicate=lambda f: f.url == "http://widget.test/control"
                ):
                    page.evaluate("""() => {
                        const f = document.querySelector('#frame');
                        f.removeAttribute('srcdoc');
                        f.src = 'http://widget.test/control';
                    }""")
            frame = page.frames[1]
            if cross_origin:
                session = page.context.new_cdp_session(frame)
                session.detach()
            adapter = PlaywrightAdapter(page)
            if mode == "closed":
                assert frame.locator("#control").count() == 0
            assert adapter.exists("#control", frame)
            assert adapter.visible("#control", frame)
            assert not adapter.exists("#missing", frame)
            assert adapter.exists("#hidden", frame)
            assert not adapter.visible("#hidden", frame)
            if mode == "closed":
                page.evaluate("document.body.style.paddingTop = '1800px'")
            adapter.click("#control", frame, timeout=1)
            assert frame.locator("body").get_attribute("data-clicked") == "true"
            assert frame.locator("body").get_attribute("data-trusted") == "true"
            if mode == "closed":
                assert page.evaluate("window.scrollY") > 0
                with pytest.raises(TimeoutError):
                    adapter.click("#disabled", frame, timeout=0.1)
                frame.evaluate("window.removeControl()")
                assert not adapter.exists("#control", frame)
        finally:
            browser.close()


@pytest.mark.parametrize("mode", ["normal", "open", "closed"])
@pytest.mark.parametrize("cross_origin", [False, True])
def test_async_shadow_control(
    fixture_server_url: str, mode: str, cross_origin: bool,
) -> None:
    async def check() -> None:
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=["--site-per-process"])
            try:
                page = await browser.new_page()
                await page.goto(f"{fixture_server_url}/shadow_controls.html?mode={mode}")
                if cross_origin:
                    inner = await page.locator("#frame").get_attribute("srcdoc")
                    assert inner is not None
                    await page.route(
                        "http://widget.test/control",
                        lambda route: route.fulfill(content_type="text/html", body=inner))
                    async with page.expect_event(
                        "framenavigated",
                        predicate=lambda f: f.url == "http://widget.test/control"
                    ):
                        await page.evaluate("""() => {
                            const f = document.querySelector('#frame');
                            f.removeAttribute('srcdoc');
                            f.src = 'http://widget.test/control';
                        }""")
                frame = page.frames[1]
                if cross_origin:
                    session = await page.context.new_cdp_session(frame)
                    await session.detach()
                adapter = AsyncPlaywrightAdapter(page)
                if mode == "closed":
                    assert await frame.locator("#control").count() == 0
                assert await adapter.exists("#control", frame)
                assert await adapter.visible("#control", frame)
                assert not await adapter.exists("#missing", frame)
                assert await adapter.exists("#hidden", frame)
                assert not await adapter.visible("#hidden", frame)
                if mode == "closed":
                    await page.evaluate("document.body.style.paddingTop = '1800px'")
                await adapter.click("#control", frame, timeout=1)
                assert await frame.locator("body").get_attribute("data-clicked") == "true"
                assert await frame.locator("body").get_attribute("data-trusted") == "true"
                if mode == "closed":
                    assert await page.evaluate("window.scrollY") > 0
                    with pytest.raises(TimeoutError):
                        await adapter.click("#disabled", frame, timeout=0.1)
                    await frame.evaluate("window.removeControl()")
                    assert not await adapter.exists("#control", frame)
            finally:
                await browser.close()
    asyncio.run(check())


@pytest.mark.parametrize("fail", [False, True])
def test_sync_cdp_resources_released(monkeypatch: pytest.MonkeyPatch, fail: bool) -> None:
    session = MagicMock()
    page = SimpleNamespace(context=SimpleNamespace(
        browser=SimpleNamespace(browser_type=SimpleNamespace(name="chromium")),
        new_cdp_session=MagicMock(return_value=session)))
    lookup = MagicMock(return_value="element")
    if fail:
        lookup.side_effect = RuntimeError("detached during lookup")
    monkeypatch.setattr("pypasser.browsers.shadow._find", lookup)
    if fail:
        with pytest.raises(RuntimeError, match="detached"):
            shadow_action(page, object(), "#control", "exists")
    else:
        assert shadow_action(page, object(), "#control", "exists")
    assert session.send.call_args.args[0] == "Runtime.releaseObjectGroup"
    session.detach.assert_called_once()


@pytest.mark.parametrize("fail", [False, True])
def test_async_cdp_resources_released(monkeypatch: pytest.MonkeyPatch, fail: bool) -> None:
    session = SimpleNamespace(send=AsyncMock(), detach=AsyncMock())
    page = SimpleNamespace(context=SimpleNamespace(
        browser=SimpleNamespace(browser_type=SimpleNamespace(name="chromium")),
        new_cdp_session=AsyncMock(return_value=session)))
    lookup = AsyncMock(return_value="element")
    if fail:
        lookup.side_effect = RuntimeError("detached during lookup")
    monkeypatch.setattr("pypasser.browsers.shadow._afind", lookup)
    if fail:
        with pytest.raises(RuntimeError, match="detached"):
            asyncio.run(ashadow_action(page, object(), "#control", "exists"))
    else:
        assert asyncio.run(ashadow_action(page, object(), "#control", "exists"))
    assert session.send.await_args.args[0] == "Runtime.releaseObjectGroup"
    session.detach.assert_awaited_once()
