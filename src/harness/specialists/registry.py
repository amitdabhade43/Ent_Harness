"""Versionable specialist profiles; no profile grants tools by default."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SpecialistProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    specialist_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    display_name: str
    responsibility: str
    execution_mode: Literal["deterministic", "deep_agent"]
    allowed_tool_ids: tuple[str, ...] = ()
    can_delegate: bool = False
    max_delegation_depth: int = Field(default=0, ge=0, le=3)
    max_tool_calls: int = Field(default=20, ge=1, le=500)
    max_model_calls: int = Field(default=0, ge=0, le=100)
    enabled: bool = False


DEFAULT_SPECIALISTS: tuple[SpecialistProfile, ...] = (
    SpecialistProfile(specialist_id="planner", display_name="Planner", responsibility="Decompose intent into bounded tasks.", execution_mode="deterministic", max_tool_calls=5),
    SpecialistProfile(specialist_id="inventory", display_name="Inventory", responsibility="Read and correlate device and asset inventory.", execution_mode="deterministic", max_tool_calls=30),
    SpecialistProfile(specialist_id="people", display_name="People", responsibility="Resolve people and organizational identities.", execution_mode="deterministic", max_tool_calls=20),
    SpecialistProfile(specialist_id="access", display_name="Access", responsibility="Evaluate and coordinate access workflows.", execution_mode="deterministic", max_tool_calls=15),
    SpecialistProfile(specialist_id="policy", display_name="Policy", responsibility="Evaluate policy and explain authorization outcomes.", execution_mode="deterministic", max_tool_calls=15),
    SpecialistProfile(specialist_id="automation", display_name="Automation", responsibility="Plan and coordinate approved automation library operations.", execution_mode="deep_agent", can_delegate=True, max_delegation_depth=1, max_tool_calls=15, max_model_calls=8),
    SpecialistProfile(specialist_id="ticketing", display_name="Ticketing", responsibility="Coordinate incident, request, and change records.", execution_mode="deterministic", max_tool_calls=20),
    SpecialistProfile(specialist_id="knowledge", display_name="Knowledge", responsibility="Research and summarize governed enterprise knowledge.", execution_mode="deep_agent", can_delegate=True, max_delegation_depth=1, max_tool_calls=20, max_model_calls=8),
)


class DuplicateSpecialistError(ValueError):
    pass


class SpecialistRegistry:
    def __init__(self, profiles: tuple[SpecialistProfile, ...] = DEFAULT_SPECIALISTS) -> None:
        self._profiles: dict[str, SpecialistProfile] = {}
        for profile in profiles:
            self.register(profile)

    def register(self, profile: SpecialistProfile) -> None:
        if profile.specialist_id in self._profiles:
            raise DuplicateSpecialistError(f"Specialist already registered: {profile.specialist_id}")
        self._profiles[profile.specialist_id] = profile.model_copy(deep=True)

    def get(self, specialist_id: str) -> SpecialistProfile:
        try:
            return self._profiles[specialist_id].model_copy(deep=True)
        except KeyError as exc:
            raise LookupError(f"Unknown specialist: {specialist_id}") from exc

    def list(self, *, include_disabled: bool = False) -> tuple[SpecialistProfile, ...]:
        values = self._profiles.values()
        if not include_disabled:
            values = (profile for profile in values if profile.enabled)
        return tuple(profile.model_copy(deep=True) for profile in sorted(values, key=lambda p: p.specialist_id))
