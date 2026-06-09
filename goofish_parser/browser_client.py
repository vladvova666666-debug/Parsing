from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from playwright.async_api import BrowserContext, Page, Response, async_playwright

from .utils import parse_json_or_jsonp


GOOFISH_HOME = "https://www.goofish.com/"
SEARCH_API = "mtop.taobao.idlemtopsearch.pc.search"
DETAIL_API = "mtop.taobao.idle.pc.detail"


class MtopCapture:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self._tasks: set[asyncio.Task[Any]] = set()

    def attach(self, page: Page) -> None:
        page.on("response", self._on_response)

    def clear(self) -> None:
        self.records.clear()

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def by_api(self, api_name: str) -> list[dict[str, Any]]:
        needle = api_name.lower()
        return [
            record
            for record in self.records
            if needle in str(record.get("api", "")).lower()
            or needle in str(record.get("url", "")).lower()
        ]

    def latest_api(self, api_name: str) -> dict[str, Any] | None:
        matches = self.by_api(api_name)
        return matches[-1] if matches else None

    def _on_response(self, response: Response) -> None:
        url = response.url.lower()
        if "mtop" not in url and "h5api" not in url:
            return
        if "goofish" not in url and "taobao" not in url:
            return
        task = asyncio.create_task(self._store_response(response))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _store_response(self, response: Response) -> None:
        try:
            text = await response.text()
            payload = parse_json_or_jsonp(text)
        except Exception:
            return
        self.records.append(
            {
                "url": response.url,
                "status": response.status,
                "api": payload.get("api") if isinstance(payload, dict) else None,
                "payload": payload,
            }
        )


class GoofishBrowser:
    def __init__(
        self,
        profile_dir: Path,
        headless: bool = False,
        slow_mo_ms: int = 0,
        timeout_ms: int = 30_000,
    ) -> None:
        self.profile_dir = profile_dir
        self.headless = headless
        self.slow_mo_ms = slow_mo_ms
        self.timeout_ms = timeout_ms
        self.playwright = None
        self.context: BrowserContext | None = None
        self.capture = MtopCapture()

    async def __aenter__(self) -> "GoofishBrowser":
        await self.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.stop()

    async def start(self) -> None:
        self.playwright = await async_playwright().start()
        self.context = await self.playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=self.headless,
            slow_mo=self.slow_mo_ms,
            viewport={"width": 1365, "height": 900},
            locale="zh-CN",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
        )
        self.context.set_default_timeout(self.timeout_ms)

    async def stop(self) -> None:
        if self.context is not None:
            await self.context.close()
            self.context = None
        if self.playwright is not None:
            await self.playwright.stop()
            self.playwright = None

    async def new_page(self) -> Page:
        if self.context is None:
            raise RuntimeError("browser context is not started")
        page = await self.context.new_page()
        self.capture.attach(page)
        return page

    async def goto(self, page: Page, url: str) -> None:
        self.capture.clear()
        await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
        await page.wait_for_load_state("domcontentloaded", timeout=self.timeout_ms)

    async def wait_for_app(self, page: Page, extra_wait_ms: int = 2500) -> None:
        await page.wait_for_timeout(extra_wait_ms)
        await self.capture.drain()

    async def mtop_request(
        self,
        page: Page,
        api: str,
        data: dict[str, Any],
        version: str = "1.0",
    ) -> dict[str, Any]:
        return await page.evaluate(
            """
            async ({ api, data, version }) => {
              const candidates = [
                window.lib && window.lib.mtop,
                window.mtop,
                window.Mtop
              ].filter(Boolean);
              const client = candidates.find((candidate) => typeof candidate.request === "function");
              if (!client) {
                return { ok: false, error: "MTOP_GLOBAL_NOT_FOUND" };
              }
              const options = {
                api,
                v: version,
                data,
                type: "originaljson",
                dataType: "json"
              };
              try {
                const result = client.request(options);
                if (result && typeof result.then === "function") {
                  return { ok: true, payload: await result };
                }
                return { ok: true, payload: result };
              } catch (error) {
                return { ok: false, error: String(error && error.message ? error.message : error) };
              }
            }
            """,
            {"api": api, "data": data, "version": version},
        )

