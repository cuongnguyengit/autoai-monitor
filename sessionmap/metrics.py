"""Vietnamese calendar boundaries and token rollups for live and archived sessions."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

_VN = timezone(timedelta(hours=7))


def bounds(now_ms):
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    day = datetime.fromtimestamp(now / 1000, _VN).replace(hour=0, minute=0, second=0, microsecond=0)
    starts = (day, day - timedelta(days=day.weekday()), day.replace(day=1))
    return now, tuple(int(t.timestamp() * 1000) for t in starts)


def usage_records(traces):
    for trace in traces:
        for node in trace["nodes"]:
            for turn in node["turns"]:
                for event in turn["events"]:
                    if event["kind"] == "llm" and event.get("end") is not None and event.get("usage"):
                        yield event["end"], event["usage"]["total"]


def periods(traces, now_ms=None):
    """Count measured completions, including zero, in the Vietnamese calendar."""
    now, starts = bounds(now_ms)
    totals = dict.fromkeys(("today", "week", "month"))
    for end, count in usage_records(traces):
        if end <= now:
            for key, start in zip(totals, starts):
                if end >= start:
                    totals[key] = (totals[key] or 0) + count
    return totals
