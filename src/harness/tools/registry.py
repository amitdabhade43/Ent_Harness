"""In-process registry facade; persistent administration is added in later phases."""

from harness.tools.contracts import ToolContract


class DuplicateToolError(ValueError):
    pass


class UnknownToolError(LookupError):
    pass


class ToolRegistry:
    """Register and resolve immutable tool contract snapshots."""

    def __init__(self) -> None:
        self._contracts: dict[str, ToolContract] = {}

    def register(self, contract: ToolContract) -> None:
        if contract.tool_id in self._contracts:
            raise DuplicateToolError(f"Tool already registered: {contract.tool_id}")
        self._contracts[contract.tool_id] = contract.model_copy(deep=True)

    def get(self, tool_id: str) -> ToolContract:
        try:
            return self._contracts[tool_id].model_copy(deep=True)
        except KeyError as exc:
            raise UnknownToolError(f"Unknown tool: {tool_id}") from exc

    def list(self, *, include_disabled: bool = False) -> tuple[ToolContract, ...]:
        values = self._contracts.values()
        if not include_disabled:
            values = (item for item in values if item.enabled)
        return tuple(item.model_copy(deep=True) for item in sorted(values, key=lambda x: x.tool_id))
