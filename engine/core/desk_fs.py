"""FamilySearch evidence in this workspace. No remote requests or inferred sync success."""
from __future__ import annotations

from .coverage import find_snapshots, read_snapshots
from .fs_bridge import fs_id_duplicates
from .desk_research import _date


class FamilySearch:
    def __init__(self, con, root):
        dates = con.execute("SELECT log_date FROM search_log WHERE id GLOB 'fs_sync_*'")
        self.last_sync = max((_date(row[0]) for row in dates), default="") or None
        self.files = 0
        self.invalid = False
        snapshots = {}
        try:
            paths = find_snapshots(root)["paths"]
            if paths:
                snapshots, self.files = read_snapshots(paths)
        except (OSError, ValueError, TypeError, AttributeError):
            self.invalid = True
        self.channels = [k for k in snapshots if k == "sources" or snapshots[k]]
        duplicates = {r["fs_id"] for r in fs_id_duplicates(con)}
        self.rows = []
        for pid, name, fs in con.execute("""
            SELECT p.id, p.full_name, p.familysearch_id FROM persons p
            JOIN person_computed pc ON pc.person_id=p.id
            WHERE pc.is_living=0 ORDER BY p.full_name, p.id
        """):
            channels = []
            if not fs:
                status = "missing"
            elif fs in duplicates:
                status = "conflict"
            elif not self.files:
                status = "unknown"
            else:
                channels = [k for k in self.channels if fs not in snapshots[k]]
                status = "unread" if channels else "read"
            self.rows.append(dict(id=pid, name=name, fs=fs, status=status, channels=channels))

    def _selected(self, ids):
        return (r for r in self.rows if ids is None or r["id"] in ids)

    def summary(self, ids):
        counts = dict(eligible=0, linked=0, missing=0, conflict=0, read=0, unread=0, unknown=0)
        for row in self._selected(ids):
            counts["eligible"] += 1
            counts["linked"] += bool(row["fs"])
            counts[row["status"]] += 1
        if not self.files:
            counts.update(read=None, unread=None)
        return dict(counts, files=self.files, invalid=self.invalid, last_sync=self.last_sync,
                    channels=self.channels)

    def page(self, ids, status, offset, limit):
        if status not in ("eligible", "linked", "missing", "conflict", "read", "unread", "unknown"):
            raise ValueError("Invalid FamilySearch filter")
        rows = [r for r in self._selected(ids) if status == "eligible" or r["status"] == status
                or (status == "linked" and r["fs"])]
        return dict(total=len(rows), rows=rows[offset:offset + limit])
