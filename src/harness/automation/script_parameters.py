"""Bounded validation for the NinjaOne script-run parameter string.

The public API exposes one string field, not a typed name/value parameter schema.
Do not invent parameter names, ordering, or quoting rules from script metadata.
"""

from typing import Any


class ScriptParameterError(ValueError):
    """A supplied parameter string is outside the documented safe envelope."""


_FORBIDDEN_VALUE_CHARS = frozenset("&|;$><!")


def find_library_script(scripts: Any, script_id: int) -> dict[str, Any]:
    """Return exactly one matching library script, never a built-in ACTION."""
    if isinstance(script_id, bool) or not isinstance(script_id, int) or script_id <= 0:
        raise ScriptParameterError("Selected library script is missing or ambiguous.")
    if not isinstance(scripts, list):
        raise ScriptParameterError("Selected library script is missing or ambiguous.")
    matches = [
        item for item in scripts
        if isinstance(item, dict)
        and item.get("type", "SCRIPT") == "SCRIPT"
        and item.get("active", True) is True
        and isinstance(item.get("id"), int)
        and not isinstance(item.get("id"), bool)
        and item.get("id") == script_id
    ]
    if len(matches) != 1:
        raise ScriptParameterError("Selected library script is missing or ambiguous.")
    return matches[0]


def validate_script_parameters(
    script: dict[str, Any],
    supplied: Any,
) -> tuple[str, list[str], str]:
    """Validate and preserve an exact caller-provided NinjaOne parameter string.

    NinjaOne documents the POST field as a string. Its public script-list response
    exposes parameter-name and variable metadata, but not a general typed mapping
    contract for serializing those fields into the POST string. Consequently this
    function never rewrites objects into guessed name=value syntax.
    """
    if not isinstance(script, dict):
        raise ScriptParameterError("Selected library script metadata is invalid.")
    if supplied is None or supplied == "":
        return "", [], ""
    if not isinstance(supplied, str):
        raise ScriptParameterError(
            "NinjaOne accepts one parameter string; named parameter objects are not supported."
        )
    if len(supplied) > 2048:
        raise ScriptParameterError("The NinjaOne parameter string exceeds 2048 characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in supplied):
        raise ScriptParameterError("The NinjaOne parameter string contains control characters.")
    if any(char in _FORBIDDEN_VALUE_CHARS for char in supplied):
        raise ScriptParameterError(
            "The NinjaOne parameter string contains a vendor-forbidden character (& | ; $ > < !)."
        )
    return supplied, [], supplied


def build_execution_parameter_payload(script: dict[str, Any], supplied: Any) -> dict[str, str]:
    """Return the unchanged, validated parameter string; never script source."""
    _normalized, _metadata, rendered = validate_script_parameters(script, supplied)
    return {"parameters": rendered}
