"""Browser service using background tab loads and bounded visible captures."""

from .service import BrowserService
from .tabs import DEFAULT_CAPTURE_WINDOWS, DEFAULT_TABS, TabPage, TabPool, acknowledged


class TabBrowserService(BrowserService):
    def __init__(
        self,
        store,
        *,
        browser_workspace=None,
        window_limit=DEFAULT_CAPTURE_WINDOWS,
        tab_limit=DEFAULT_TABS,
        helper=None,
        **options,
    ):
        super().__init__(
            store, browser_workspace=browser_workspace, window_limit=tab_limit, **options
        )
        self.browser_mode = "tabs"
        self.window_limit = window_limit
        self.pool = TabPool(
            self.browser_workspace,
            windows=window_limit,
            tabs=tab_limit,
            helper=helper,
            event=lambda kind, data: store.event(
                kind,
                "browser",
                data,
                key=kind + ":" + data["pool"] + (":" + data["lease"] if data.get("lease") else ""),
            ),
        )
        self.browser_factory = lambda workspace, operation: TabPage(self.pool, operation)

    async def close(self):
        await super().close()
        await acknowledged(self.pool.close())
