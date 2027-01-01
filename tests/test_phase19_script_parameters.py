import pytest

from harness.automation.script_parameters import (
    ScriptParameterError, build_execution_parameter_payload,
    find_library_script, validate_script_parameters,
)
from harness.integrations.ninjaone.adapter import serialize_script_parameters


def sample_script():
    return {
        "id": 42, "type": "SCRIPT", "name": "Example script",
        "scriptParameters": [
            {"name": "ComputerName", "required": True},
            {"name": "Mode", "required": False, "defaultValue": "safe"},
        ],
        "scriptVariables": [{"name": "Region", "mandatory": True}],
    }


def test_declared_parameters_are_normalized_and_serialized_in_catalogue_order():
    normalized, order, rendered = validate_script_parameters(
        sample_script(), {"computername":"PC-12","Region":"eu-west"}
    )
    assert normalized == {"ComputerName":"PC-12","Region":"eu-west"}
    assert order == ["ComputerName","Mode","Region"]
    assert rendered == "ComputerName=PC-12 Region=eu-west"


def test_unknown_missing_and_unsafe_parameter_values_are_rejected():
    with pytest.raises(ScriptParameterError, match="not declared"):
        validate_script_parameters(sample_script(), {"Unknown":"value"})
    with pytest.raises(ScriptParameterError, match="Required"):
        validate_script_parameters(sample_script(), {"ComputerName":"PC-12"})
    with pytest.raises(ScriptParameterError, match="unsupported"):
        validate_script_parameters(sample_script(), {"ComputerName":"PC;Remove-Item","Region":"eu"})
    with pytest.raises(ScriptParameterError, match="unsupported"):
        validate_script_parameters(sample_script(), {"ComputerName":"PC NAME","Region":"eu"})


def test_only_unique_existing_library_scripts_are_eligible():
    assert find_library_script([sample_script()],42)["name"] == "Example script"
    with pytest.raises(ScriptParameterError,match="missing or ambiguous"):
        find_library_script([sample_script(),sample_script()],42)
    with pytest.raises(ScriptParameterError,match="missing or ambiguous"):
        find_library_script([{"id":42,"type":"ACTION"}],42)


def test_connector_serialization_requires_exact_declared_order_and_safe_value():
    assert serialize_script_parameters({"Name":"PC-12","Region":"eu"},["Name","Region"]) == "Name=PC-12 Region=eu"
    with pytest.raises(ValueError):
        serialize_script_parameters({"Name":"PC-12"},["Name","Region"])
    with pytest.raises(ValueError):
        serialize_script_parameters({"Name":"PC;cmd"},["Name"])


def test_parameter_contract_does_not_include_script_source():
    payload=build_execution_parameter_payload(sample_script(),{"ComputerName":"PC-12","Region":"eu"})
    assert payload["parameter_string"] == "ComputerName=PC-12 Region=eu"
    assert "script_source" not in payload
    assert "powershell" not in payload
