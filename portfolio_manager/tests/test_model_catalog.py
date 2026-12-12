import threading
import time
import unittest

from portfolio_autopilot.codex_relay.model_catalog import read_model_catalog
from portfolio_autopilot.codex_relay.codex import Codex
from portfolio_autopilot.codex_relay.config import Config
from portfolio_manager.model_catalog import ModelCatalog


class Peer:
    def __init__(self, pages):
        self.pages = iter(pages)
        self.calls = []
        self.closed = False

    def request(self, method, params):
        self.calls.append((method, params))
        if method != "model/list":
            raise AssertionError("Catalog discovery dispatched a non-catalog request")
        return next(self.pages)

    def close(self):
        self.closed = True


class CatalogTests(unittest.TestCase):
    def test_paginated_catalog_is_filtered_and_no_turn_started(self):
        peer = Peer([
            {"data": [{"model": "a", "supportedReasoningEfforts": [
                {"reasoningEffort": "low"}, {"reasoningEffort": "high"}]},
                {"model": "hidden", "hidden": True}], "nextCursor": "second"},
            {"data": [{"model": "b"}, {"model": "disabled", "available": False}]}])
        runtime = Codex(Config(), rpc_factory=lambda *_args, **_kwargs: peer)
        self.assertEqual(runtime.list_models(threading.Event()), {"a": ["low", "high"], "b": None})
        self.assertEqual(peer.calls, [("model/list", {"limit": 100}),
                                     ("model/list", {"limit": 100, "cursor": "second"})])
        self.assertTrue(peer.closed)

    def test_repeated_cursor_is_not_an_infinite_loop(self):
        peer = Peer([{"data": [], "nextCursor": "again"}, {"data": [], "nextCursor": "again"}])
        with self.assertRaises(ValueError):
            read_model_catalog(peer)

    def test_shared_cache_deduplicates_requests_and_refreshes_explicitly(self):
        started = threading.Event()
        release = threading.Event()
        calls = []
        def discover(stop):
            calls.append(1)
            started.set()
            release.wait(3)
            return {"fixture": ["low"]}
        cache = ModelCatalog(discover)
        self.addCleanup(cache.close)
        self.addCleanup(release.set)
        self.assertTrue(cache.refresh())
        self.assertTrue(started.wait(3))
        self.assertFalse(cache.refresh(force=True))
        release.set()
        deadline = time.monotonic() + 3
        while cache.snapshot()[0] == "loading" and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(cache.snapshot()[:3], ("ready", {"fixture": ["low"]}, ""))
        self.assertFalse(cache.refresh())
        self.assertTrue(cache.refresh(force=True))
        cache.executor.shutdown(wait=True)
        self.assertEqual(len(calls), 2)
