from app.subscriptions import new_subscription_ids


def test_subscription_diff_returns_items_before_last_seen() -> None:
    entries = [{"id": "new-2"}, {"id": "new-1"}, {"id": "old"}]
    assert new_subscription_ids("old", entries) == ["new-2", "new-1"]


def test_subscription_diff_returns_all_items_for_first_check() -> None:
    assert new_subscription_ids(None, [{"id": "a"}, {"id": "b"}]) == ["a", "b"]
