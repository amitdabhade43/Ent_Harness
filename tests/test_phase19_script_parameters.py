import pytest

from harness.automation.script_parameters import (
    ScriptParameterError,
    build_execution_parameter_payload,
    find_library_script,
    validate_script_parameters,
)


def sample_script():
    return {
        "id": 42,
        "type": "SCRIPT",
        "name": "Example script",
        "scriptParameters": ["preset one", "preset two"],
        "scriptVariables": [{
            "id": "variable-1",
            "name": "Region",
            "type": "TEXT",
            "required": True,
            "defaultValue": "",
            "valueList": [],
        }],
    }


def test_parameter_string_is_preserved_without_guessing_a_name_value_schema():
    supplied = '"Peter Smith" Pa5sW0rd'
    normalized, metadata, rendered = validate_script_parameters(sample_script(), supplied)
    assert normalized == supplied
    assert metadata == []
    assert rendered == supplied


def test_empty_parameters_are_allowed_and_parameter_objects_are_rejected():
    assert validate_script_parameters(sample_script(), None) == ("", [], "")
    assert validate_script_parameters(sample_script(), "") == ("", [], "")
    with pytest.raises(ScriptParameterError, match="one parameter string"):
        validate_script_parameters(sample_script(), {"Region": "eu-west"})


@pytest.mark.parametrize("forbidden", ["a&b", "a|b", "a;b", "a$b", "a>b", "a<b", "a!b"])
def test_ninjaone_documented_forbidden_parameter_characters_are_rejected(forbidden):
    with pytest.raises(ScriptParameterError, match="vendor-forbidden"):
        validate_script_parameters(sample_script(), forbidden)


def test_parameter_string_rejects_control_characters_and_oversize_values():
    with pytest.raises(ScriptParameterError, match="control characters"):
        validate_script_parameters(sample_script(), "value\nwith-newline")
    with pytest.raises(ScriptParameterError, match="2048"):
        validate_script_parameters(sample_script(), "x" * 2049)


def test_only_unique_existing_library_scripts_are_eligible():
    assert find_library_script([sample_script()], 42)["name"] == "Example script"
    with pytest.raises(ScriptParameterError, match="missing or ambiguous"):
        find_library_script([sample_script(), sample_script()], 42)
    with pytest.raises(ScriptParameterError, match="missing or ambiguous"):
        find_library_script([{"id": 42, "type": "ACTION"}], 42)


def test_parameter_payload_never_contains_script_source_or_rewrites_arguments():
    supplied = '"Peter Smith" Pa5sW0rd'
    payload = build_execution_parameter_payload(sample_script(), supplied)
    assert payload == {"parameters": supplied}
    assert "script_source" not in payload
    assert "powershell" not in payload
