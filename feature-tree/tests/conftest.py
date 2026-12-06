# tests/conftest.py
"""Keep tests off the network and away from the background embedding worker."""
import httpx
import pytest

from feature_tree import embeddings, mcp_server


@pytest.fixture(autouse=True)
def no_network_or_worker(monkeypatch):
    def blocked(*args, **kwargs):
        raise httpx.ConnectError("tests don't make network requests")

    monkeypatch.setattr(embeddings.httpx, "post", blocked)
    monkeypatch.setattr(mcp_server, "_ensure_embed_worker", lambda: None)
