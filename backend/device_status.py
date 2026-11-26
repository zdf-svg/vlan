from collections import defaultdict
from datetime import datetime, timedelta, timezone


FRESH_FOR = timedelta(minutes=15)
LABELS = {
    "reachable": "管理可达",
    "unreachable": "管理不可达",
    "stale": "状态已过期",
    "unknown": "状态未知",
}


def observation_time(record):
    try:
        value = datetime.fromisoformat(record.get("observedAt") or "")
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo is not None else None


def status(records, now):
    dated = [(observation_time(record), record) for record in records]
    valid = [(time, record) for time, record in dated if time is not None and time <= now]
    checks = [(time, record) for time, record in valid if record.get("reachability") in ("reachable", "unreachable")]
    time, evidence = max(checks or valid, key=lambda item: item[0], default=(None, records[0] if records else {}))
    state = "unknown"
    if checks:
        state = evidence["reachability"] if now - time <= FRESH_FOR else "stale"
    return {
        "state": state, "label": LABELS[state],
        "source": evidence.get("source"), "observedAt": evidence.get("observedAt"),
        "observationId": evidence.get("id"),
    }


def with_device_statuses(inventory, observations, now=None):
    assessed_at = now or datetime.now(timezone.utc)
    by_device = defaultdict(list)
    for observation in observations:
        by_device[observation["deviceId"]].append(observation)
    return [
        {**device, "status": status(by_device[device["id"]], assessed_at)}
        for device in inventory
    ]
