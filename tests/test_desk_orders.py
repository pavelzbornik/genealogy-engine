"""Private commissions never alter the tracker or agent queue."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.core.desk_orders import Orders
from engine.core.desk_queue import DeskQueue, QueueConflict


def save(store, action="save", **fields):
    return store.change(store.read()["revision"], action, fields, {"a", "b"}, {"thread"}, {"p", "q"})


def test_lifecycle(tmp_path):
    queue = DeskQueue(tmp_path)
    store = Orders(queue.path)
    key = save(store, brief="Two scans", questions=["a", "b"], thread="thread")
    assert Orders(queue.path).read()["links"] == {"thread": key}
    assert Orders(DeskQueue(tmp_path / "other").path).read()["orders"] == {}
    save(store, id=key, brief="Register", provider="Hall", quote="0.10", currency="CZK",
         due="2027-01-04", stage="quoted", result="Found", questions=["b"])
    assert store.read()["orders"][key]["quote"] == "0.10"
    save(store, "labels", thread="thread", people=["p", "q"])
    save(store, "labels", thread="thread", people=[])
    save(store, "undo")
    assert store.read()["labels"] == {"thread": ["p", "q"]}
    second = save(store, brief="Check")
    save(store, "link", id=second, thread="thread")
    save(store, "undo")
    assert store.read()["links"]["thread"] == key
    save(store, "archive", id=key)
    with pytest.raises(ValueError):
        save(store, "remove", id=key)
    save(store, "restore", id=key)
    assert store.read()["orders"][key]["stage"] == "quoted"
    save(store, "link", thread="thread")
    save(store, "archive", id=key)
    save(store, "remove", id=key)
    assert key not in store.read()["orders"]
    save(store, "undo")
    assert store.read()["orders"][key]["questions"] == ["b"]
    assert queue.state()["revision"] == 0


@pytest.mark.parametrize("changes", [dict(brief=" "), dict(quote="NaN"), dict(quote="-1"), dict(currency="US"),
                                     dict(questions=["x"]), dict(thread="missing"), dict(due="bad"), dict(stage="sent")])
def test_bad_input(tmp_path, changes):
    store = Orders(DeskQueue(tmp_path).path)
    with pytest.raises(ValueError):
        save(store, **dict({"brief": "Search"}, **changes))
    assert store.read()["revision"] == 0


def test_parallel(tmp_path):
    store = Orders(DeskQueue(tmp_path).path)

    def try_save(n):
        try:
            return store.change(0, "save", {"brief": str(n)}, set(), set(), set())
        except QueueConflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(k) for k in pool.map(try_save, range(2))) == 1
    save(store, "undo")
    assert not store.read()["orders"]
    assert save(store, brief="New") != "R-1"


def test_undo_rechecks_references(tmp_path):
    store = Orders(DeskQueue(tmp_path).path)
    save(store, "labels", thread="thread", people=["p"])
    save(store, "labels", thread="thread", people=[])
    with pytest.raises(QueueConflict):
        store.change(2, "undo", {}, set(), {"thread"}, set())
    assert store.read()["labels"] == {}
    save(store, "undo")
    assert store.read()["labels"] == {"thread": ["p"]}


def test_missing_thread_can_only_be_detached(tmp_path):
    store = Orders(DeskQueue(tmp_path).path)
    key = save(store, brief="Copies", thread="thread")
    other = save(store, brief="Second search")
    save(store, "archive", id=key)
    for fields in (dict(thread="thread", id=other), dict(thread="unknown")):
        with pytest.raises(ValueError):
            store.change(3, "link", fields, set(), set(), set())
    store.change(3, "link", dict(thread="thread"), set(), set(), set())
    assert not store.read()["links"]
    with pytest.raises(QueueConflict):
        store.change(4, "undo", {}, set(), set(), set())
    save(store, "remove", id=key)
    assert key not in store.read()["orders"]
