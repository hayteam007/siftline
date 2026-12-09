from .base import SeenStore
from .memory import MemorySeenStore
from .sqlite import SqliteSeenStore

__all__ = ["SeenStore", "MemorySeenStore", "SqliteSeenStore", "open_store"]


def open_store(path: str | None) -> SeenStore:
    """Return a SQLite store at ``path``, or an in-memory store if ``path`` is empty."""
    return SqliteSeenStore(path) if path else MemorySeenStore()
