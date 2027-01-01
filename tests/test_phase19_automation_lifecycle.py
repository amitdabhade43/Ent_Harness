import pytest
from pydantic import ValidationError

from harness.api.routes.automation import ScriptBatchCreateRequest, _batch_rollup
from harness.execution.ninjaone_activity import correlate_script_activity


def _target(device_id: int) -> dict:
    return {"device_id": device_id, "run_as": "SYSTEM"}


def test_script_batch_request_is_bounded_and_rejects_duplicate_devices():
    batch = ScriptBatchCreateRequest(
        script_id=42,
        targets=[_target(101), _target(102)],
        parameters="PC-12",
    )
    assert len(batch.targets) == 2
    with pytest.raises(ValidationError, match="same device more than once"):
        ScriptBatchCreateRequest(
            script_id=42,
            targets=[_target(101), _target(101)],
        )
    with pytest.raises(ValidationError):
        ScriptBatchCreateRequest(
            script_id=42,
            targets=[_target(device_id) for device_id in range(1, 12)],
        )


def test_batch_rollup_distinguishes_accepted_unknown_and_terminal_states():
    assert _batch_rollup([{"status": "pending_approval"}, {"status": "approved"}]) == "partially_approved"
    assert _batch_rollup([{"status": "accepted"}, {"status": "running"}]) == "running"
    assert _batch_rollup([{"status": "completed"}, {"status": "failed"}]) == "partial_failed"
    assert _batch_rollup([{"status": "unknown"}, {"status": "accepted"}]) == "unknown"
    assert _batch_rollup([{"status": "completed"}, {"status": "completed"}]) == "completed"


def _activity(activity_id=11, *, status_code="COMPLETED", activity_result="SUCCESS"):
    return {
        "id": activity_id,
        "activityTime": 1_800_000_000_000,
        "deviceId": 101,
        "activityType": "SCRIPTING",
        "statusCode": status_code,
        "activityResult": activity_result,
        "sourceName": "Approved Library Script",
    }


def test_only_unique_post_submit_device_scripting_activity_confirms_completion():
    result = correlate_script_activity(
        [_activity()],
        device_id=101,
        activity_cursor=10,
        submitted_at_epoch=1_800_000_000,
        script_name="Approved Library Script",
    )
    assert result["status"] == "completed"
    assert result["activity_id"] == 11
    assert result["activity_type"] == "SCRIPTING"
    assert result["output_available"] is False
    assert result["exit_code"] is None


def test_ambiguous_old_wrong_device_or_wrong_activity_never_confirms_completion():
    cases = [
        ([_activity(activity_id=10)], 10, 101),
        ([_activity(), _activity(activity_id=12)], 10, 101),
        ([{**_activity(), "deviceId": 103}], 10, 101),
        ([{**_activity(), "activityType": "ACTIONSET"}], 10, 101),
    ]
    for activities, cursor, device_id in cases:
        result = correlate_script_activity(
            activities,
            device_id=device_id,
            activity_cursor=cursor,
            submitted_at_epoch=1_800_000_000,
            script_name="Approved Library Script",
        )
        assert result["status"] == "accepted"
    no_cursor = correlate_script_activity(
        [_activity()],
        device_id=101,
        activity_cursor=None,
        submitted_at_epoch=1_800_000_000,
        script_name="Approved Library Script",
    )
    assert no_cursor["status"] == "unknown"


def test_terminal_activity_failure_is_not_reported_as_success():
    result = correlate_script_activity(
        [_activity(status_code="COMPLETED", activity_result="FAILURE")],
        device_id=101,
        activity_cursor=10,
        submitted_at_epoch=1_800_000_000,
        script_name="Approved Library Script",
    )
    assert result["status"] == "failed"
    assert result["exit_code"] is None
