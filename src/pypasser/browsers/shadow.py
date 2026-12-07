"""Chromium CDP fallback for elements inside closed shadow roots."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Literal
from uuid import uuid4

Action = Literal["exists", "visible", "click"]

_QUERY = """function(css) { return this.querySelector(css); }"""
_VISIBLE = """function() {
    const style = getComputedStyle(this);
    const rect = this.getBoundingClientRect();
    return this.isConnected && style.visibility !== 'hidden' &&
        style.visibility !== 'collapse' && rect.width > 0 && rect.height > 0;
}"""
_ENABLED = """function() {
    return !this.matches(':disabled') && this.getAttribute('aria-disabled') !== 'true';
}"""
_HIT_TARGET = """function() {
    const rect = this.getBoundingClientRect();
    const hit = this.getRootNode().elementFromPoint(
        rect.x + rect.width / 2, rect.y + rect.height / 2);
    return hit === this || (hit !== null && this.contains(hit));
}"""


def _root_ids(node: dict[str, Any], inside_closed: bool = False) -> list[int]:
    roots = []
    for root in node.get("shadowRoots", []):
        closed = inside_closed or root.get("shadowRootType") == "closed"
        if closed:
            roots.append(root["nodeId"])
        roots.extend(_root_ids(root, closed))
    for child in node.get("children", []):
        roots.extend(_root_ids(child, inside_closed))
    return roots


def _supported(page: Any, frame: Any) -> bool:
    browser = page.context.browser
    return (
        frame is not None
        and not isinstance(frame, str)
        and browser is not None
        and browser.browser_type.name == "chromium"
    )


def _object_id(result: dict[str, Any]) -> str | None:
    if "exceptionDetails" in result:
        raise RuntimeError("Closed shadow DOM evaluation failed")
    return result["result"].get("objectId")


def _call_params(object_id: str, function: str) -> dict[str, Any]:
    return {
        "objectId": object_id,
        "functionDeclaration": function,
        "returnByValue": True,
    }


def _point(model: dict[str, Any]) -> tuple[float, float]:
    quad = model["model"]["border"]
    return sum(quad[::2]) / 4, sum(quad[1::2]) / 4


def _mouse_events(x: float, y: float) -> list[dict[str, Any]]:
    return [
        {"type": "mouseMoved", "x": x, "y": y},
        {
            "type": "mousePressed", "x": x, "y": y,
            "button": "left", "buttons": 1, "clickCount": 1,
        },
        {
            "type": "mouseReleased", "x": x, "y": y,
            "button": "left", "buttons": 0, "clickCount": 1,
        },
    ]


def _frame_document(node: dict[str, Any], url: str) -> dict[str, Any]:
    matches = []

    def visit(current: dict[str, Any]) -> None:
        if current.get("nodeName") == "#document" and current.get("documentURL") == url:
            matches.append(current)
        if "contentDocument" in current:
            visit(current["contentDocument"])
        for key in ("children", "shadowRoots"):
            for child in current.get(key, []):
                visit(child)

    visit(node)
    if len(matches) != 1:
        raise RuntimeError("Cannot uniquely identify closed shadow frame document")
    return matches[0]


def _find(session: Any, css: str, frame_url: str | None, group: str) -> str | None:
    document = session.send("DOM.getDocument", {"depth": -1, "pierce": True})
    root_document = document["root"]
    if frame_url is not None:
        root_document = _frame_document(root_document, frame_url)
    for node_id in _root_ids(root_document):
        root = session.send(
            "DOM.resolveNode", {"nodeId": node_id, "objectGroup": group}
        )["object"]["objectId"]
        result = session.send(
            "Runtime.callFunctionOn",
            {
                "objectId": root,
                "functionDeclaration": _QUERY,
                "arguments": [{"value": css}],
                "objectGroup": group,
            },
        )
        found = _object_id(result)
        if found:
            return found
    return None


async def _afind(session: Any, css: str, frame_url: str | None, group: str) -> str | None:
    document = await session.send("DOM.getDocument", {"depth": -1, "pierce": True})
    root_document = document["root"]
    if frame_url is not None:
        root_document = _frame_document(root_document, frame_url)
    for node_id in _root_ids(root_document):
        resolved = await session.send(
            "DOM.resolveNode", {"nodeId": node_id, "objectGroup": group}
        )
        result = await session.send(
            "Runtime.callFunctionOn",
            {
                "objectId": resolved["object"]["objectId"],
                "functionDeclaration": _QUERY,
                "arguments": [{"value": css}],
                "objectGroup": group,
            },
        )
        found = _object_id(result)
        if found:
            return found
    return None


def shadow_action(
    page: Any, frame: Any, css: str, action: Action,
    timeout: float = 10, force: bool = False,
) -> bool:
    if not _supported(page, frame):
        return False
    from playwright.sync_api import Error

    deadline = time.monotonic() + timeout
    group = f"pypasser-shadow-{uuid4().hex}"
    frame_url = None
    try:
        session = page.context.new_cdp_session(frame)
    except Error as exc:
        if "does not have a separate CDP session" not in str(exc):
            raise
        session = page.context.new_cdp_session(page)
        frame_url = frame.url
    try:
        while True:
            element = _find(session, css, frame_url, group)
            if element is None:
                if action != "click":
                    return False
            elif action == "exists":
                return True
            else:
                visible = session.send(
                    "Runtime.callFunctionOn", _call_params(element, _VISIBLE)
                )["result"]["value"]
                if action == "visible":
                    return bool(visible)
                enabled = session.send(
                    "Runtime.callFunctionOn", _call_params(element, _ENABLED)
                )["result"]["value"]
                if visible and (enabled or force):
                    if frame_url is None:
                        frame.frame_element().scroll_into_view_if_needed(
                            timeout=max(1, int((deadline - time.monotonic()) * 1000))
                        )
                    session.send("DOM.scrollIntoViewIfNeeded", {"objectId": element})
                    hit = session.send(
                        "Runtime.callFunctionOn", _call_params(element, _HIT_TARGET)
                    )["result"]["value"]
                    if hit or force:
                        model = session.send("DOM.getBoxModel", {"objectId": element})
                        x, y = _point(model)
                        # Geometry is in this CDP target's viewport, not always the page's.
                        for event in _mouse_events(x, y):
                            session.send("Input.dispatchMouseEvent", event)
                        return True
            if time.monotonic() >= deadline:
                raise TimeoutError("Closed shadow element is not ready for click")
            session.send("Runtime.releaseObjectGroup", {"objectGroup": group})
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
    finally:
        try:
            session.send("Runtime.releaseObjectGroup", {"objectGroup": group})
        finally:
            session.detach()


async def ashadow_action(
    page: Any, frame: Any, css: str, action: Action,
    timeout: float = 10, force: bool = False,
) -> bool:
    if not _supported(page, frame):
        return False
    from playwright.async_api import Error

    deadline = time.monotonic() + timeout
    group = f"pypasser-shadow-{uuid4().hex}"
    frame_url = None
    try:
        session = await page.context.new_cdp_session(frame)
    except Error as exc:
        if "does not have a separate CDP session" not in str(exc):
            raise
        session = await page.context.new_cdp_session(page)
        frame_url = frame.url
    try:
        while True:
            element = await _afind(session, css, frame_url, group)
            if element is None:
                if action != "click":
                    return False
            elif action == "exists":
                return True
            else:
                state = await session.send(
                    "Runtime.callFunctionOn", _call_params(element, _VISIBLE)
                )
                visible = state["result"]["value"]
                if action == "visible":
                    return bool(visible)
                state = await session.send(
                    "Runtime.callFunctionOn", _call_params(element, _ENABLED)
                )
                enabled = state["result"]["value"]
                if visible and (enabled or force):
                    if frame_url is None:
                        owner = await frame.frame_element()
                        await owner.scroll_into_view_if_needed(
                            timeout=max(1, int((deadline - time.monotonic()) * 1000))
                        )
                    await session.send(
                        "DOM.scrollIntoViewIfNeeded", {"objectId": element}
                    )
                    state = await session.send(
                        "Runtime.callFunctionOn", _call_params(element, _HIT_TARGET)
                    )
                    if state["result"]["value"] or force:
                        model = await session.send(
                            "DOM.getBoxModel", {"objectId": element}
                        )
                        x, y = _point(model)
                        for event in _mouse_events(x, y):
                            await session.send("Input.dispatchMouseEvent", event)
                        return True
            if time.monotonic() >= deadline:
                raise TimeoutError("Closed shadow element is not ready for click")
            await session.send(
                "Runtime.releaseObjectGroup", {"objectGroup": group}
            )
            await asyncio.sleep(min(0.05, max(0, deadline - time.monotonic())))
    finally:
        try:
            await session.send(
                "Runtime.releaseObjectGroup", {"objectGroup": group}
            )
        finally:
            await session.detach()
