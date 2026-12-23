from __future__ import annotations

from collections.abc import Iterable

from .media import extract_flat_entries

def new_subscription_ids(previous_id: str | None, entries: Iterable[dict[str, object]]) -> list[str]:
    ids = [str(entry["id"]) for entry in entries if entry.get("id")]
    if not previous_id:
        return ids
    try:
        return ids[: ids.index(previous_id)]
    except ValueError:
        return ids


