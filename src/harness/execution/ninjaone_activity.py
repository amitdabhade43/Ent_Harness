"""Conservative correlation of NinjaOne SCRIPTING activities with a library-script run."""

from datetime import datetime, timezone
from typing import Any


def _epoch_seconds(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if number <= 0:
            return None
        return number / 1000 if number > 10_000_000_000 else number
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            return None
    return None


def correlate_script_activity(
    activities: Any,
    *,
    device_id: int,
    activity_cursor: int | None,
    submitted_at_epoch: int,
    script_name: str,
) -> dict[str, Any]:
    """Advance status only for one exact, new, post-submit activity on the target device."""
    if activity_cursor is None:
        return {"status": "unknown", "correlation": "activity-cursor-unavailable"}
    if not isinstance(activities, list):
        return {"status": "unknown", "correlation": "activity-list-unavailable"}

    expected_name = script_name.strip().casefold()
    candidates: list[dict[str, Any]] = []
    for item in activities:
        if not isinstance(item, dict):
            continue
        activity_id = item.get("id")
        item_device_id = item.get("deviceId")
        if (
            isinstance(activity_id, bool)
            or not isinstance(activity_id, int)
            or activity_id <= activity_cursor
            or isinstance(item_device_id, bool)
            or item_device_id != device_id
        ):
            continue
        if str(item.get("activityType") or "").upper() != "SCRIPTING":
            continue
        names = {
            value.strip().casefold()
            for value in (item.get("sourceName"), item.get("subject"))
            if isinstance(value, str) and value.strip()
        }
        if not expected_name or expected_name not in names:
            continue
        activity_time = _epoch_seconds(item.get("activityTime"))
        if activity_time is None or activity_time < submitted_at_epoch - 5:
            continue
        candidates.append(item)

    if not candidates:
        return {"status": "accepted", "correlation": "no-matching-script-activity"}
    if len(candidates) != 1:
        return {"status": "accepted", "correlation": "ambiguous-script-activity"}

    activity = candidates[0]
    status_code = str(activity.get("statusCode") or "").strip().upper()
    status_text = str(activity.get("status") or "").strip().casefold()
    activity_result = str(activity.get("activityResult") or "").strip().upper()
    if status_code in {"START_REQUESTED", "QUEUED", "STARTED", "IN_PROCESS"} or (
        status_text and any(word in status_text for word in ("queued", "running", "in progress"))
    ):
        state = "running"
    elif activity_result == "SUCCESS" and (
        status_code in {"COMPLETED", "COMPLETE", "SUCCESS"}
        or "completed" in status_text or "success" in status_text
    ):
        state = "completed"
    elif activity_result in {"FAILURE", "UNSUPPORTED", "UNCOMPLETED"} or (
        status_code in {"CANCELLED", "CANCELED", "BLOCKED", "FAILED"}
        or any(word in status_text for word in ("failed", "cancelled", "canceled", "blocked"))
    ):
        state = "failed"
    else:
        state = "accepted"

    return {
        "status": state,
        "correlation": "unique-scripting-activity",
        "activity_id": activity["id"],
        "activity_type": "SCRIPTING",
        "status_code": status_code or None,
        "activity_result": activity_result or None,
        "activity_time_epoch": _epoch_seconds(activity.get("activityTime")),
        "output_available": False,
        "exit_code": None,
    }
