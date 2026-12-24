from __future__ import annotations

from typing import Any

from packages.common.schemas import NDREvent
from tms_adapter.base import BaseTMSProvider


class NDRPoller:
    """Paginated NDR poller (50/page) resilient to dropped webhooks."""

    def __init__(self, provider: BaseTMSProvider, per_page: int = 50) -> None:
        self.provider = provider
        self.per_page = min(max(per_page, 1), 50)

    async def poll_open_ndrs(
        self,
        *,
        max_pages: int | None = None,
        api_key: str | None = None,
    ) -> list[NDREvent]:
        events: list[NDREvent] = []
        page: int | None = 1
        pages_fetched = 0

        while page is not None:
            if max_pages is not None and pages_fetched >= max_pages:
                break
            resp: dict[str, Any] = await self.provider.list_open_ndrs(
                page=page,
                per_page=self.per_page,
                status="open",
                api_key=api_key,
            )
            batch = resp.get("data", [])
            events.extend(batch)
            pages_fetched += 1
            next_page = resp.get("next_page")
            if not batch or next_page is None or next_page == page:
                break
            page = int(next_page)

        return events
