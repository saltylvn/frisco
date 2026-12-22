"""Account routing: who owns an unowned account. Pure.

Inputs are ids, state, segment, tier and owner only: no names, emails or transcript text. The
only I/O is `load_routing_rules`, which reads one TOML file with tomllib.

Rules, in order: territory (by state), then segment -> team, then round-robin inside the
team's owners for that territory, skipping owners at the team's capacity. Tier C is never
routed. An owned account is never assigned: it yields a reassignment proposal for a human to
approve, and only when its owner is not among the owners the rules would pick.
"""

import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

UnroutedReason = Literal[
    "unknown_territory", "unknown_segment", "no_owner_in_territory", "team_full"
]


class RoutingOwner(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    territory: str


class RoutingTeam(BaseModel):
    model_config = ConfigDict(frozen=True)

    capacity: int = Field(ge=1)  # most accounts one owner may hold
    owners: list[RoutingOwner] = Field(min_length=1)  # order is the round-robin order


class RoutingRules(BaseModel):
    """Settings from config/routing.toml."""

    model_config = ConfigDict(frozen=True)

    territories: dict[str, list[str]] = Field(min_length=1)  # territory -> state codes
    segments: dict[str, str] = Field(min_length=1)  # segment key -> team
    teams: dict[str, RoutingTeam] = Field(min_length=1)

    @model_validator(mode="after")
    def _references_exist(self) -> Self:
        seen: dict[str, str] = {}
        for territory, states in self.territories.items():
            for s in states:
                if s in seen:
                    raise ValueError(f"state {s} is in both {seen[s]} and {territory}")
                seen[s] = territory
        for segment, team in self.segments.items():
            if team not in self.teams:
                raise ValueError(f"segment {segment} names unknown team {team}")
        for name, team in self.teams.items():
            for o in team.owners:
                if o.territory not in self.territories:
                    raise ValueError(f"owner {o.id} in team {name} has unknown territory")
        return self


def load_routing_rules(path: Path) -> RoutingRules:
    """Load and validate the rules; any problem is one ValueError naming the file."""
    try:
        with Path(path).open("rb") as f:
            raw = tomllib.load(f)
        return RoutingRules.model_validate(raw)
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValidationError) as e:
        raise ValueError(f"routing config {Path(path).name} is invalid: {e}") from e


class RoutingCompany(BaseModel):
    """A company as read from the CRM and scored: ids and categories only."""

    model_config = ConfigDict(frozen=True)

    company_id: str
    state: str
    segment: str
    tier: Literal["A", "B", "C"]
    owner: str | None = None


class Assignment(BaseModel):
    model_config = ConfigDict(frozen=True)

    company_id: str
    owner: str


class ReassignmentProposal(BaseModel):
    """For a human to approve; never applied by routing."""

    model_config = ConfigDict(frozen=True)

    company_id: str
    current_owner: str
    proposed_owner: str


class Unrouted(BaseModel):
    model_config = ConfigDict(frozen=True)

    company_id: str
    reason: UnroutedReason


class RoutingResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    assignments: list[Assignment] = Field(default_factory=list)
    reassignments: list[ReassignmentProposal] = Field(default_factory=list)
    unrouted: list[Unrouted] = Field(default_factory=list)


def _state_territory(rules: RoutingRules, state: str) -> str | None:
    for territory, states in rules.territories.items():
        if state in states:
            return territory
    return None


def route(
    companies: Sequence[RoutingCompany],
    rules: RoutingRules,
    current_load: Mapping[str, int],
) -> RoutingResult:
    """Assign unowned companies; propose moves for owned ones. Deterministic.

    Companies are handled in company_id order, whatever the input order. Round-robin starts at
    the first owner of each (team, territory) group on every run; `current_load` is accounts
    already held per owner id (absent means 0).
    """
    load = dict(current_load)
    cursor: dict[tuple[str, str], int] = {}
    result = RoutingResult()

    for c in sorted(companies, key=lambda x: x.company_id):
        if c.tier == "C":
            continue
        territory = _state_territory(rules, c.state)
        if territory is None:
            reason: UnroutedReason | None = "unknown_territory"
            team_name = None
        else:
            reason = None
            team_name = rules.segments.get(c.segment)
            if team_name is None:
                reason = "unknown_segment"
        if reason is not None or territory is None or team_name is None:
            if c.owner is None and reason is not None:
                result.unrouted.append(Unrouted(company_id=c.company_id, reason=reason))
            continue

        team = rules.teams[team_name]
        group = [o.id for o in team.owners if o.territory == territory]

        if c.owner is not None:
            if c.owner in group:
                continue
            free = next((o for o in group if load.get(o, 0) < team.capacity), None)
            if free is not None:
                result.reassignments.append(
                    ReassignmentProposal(
                        company_id=c.company_id, current_owner=c.owner, proposed_owner=free
                    )
                )
            continue

        if not group:
            result.unrouted.append(
                Unrouted(company_id=c.company_id, reason="no_owner_in_territory")
            )
            continue

        key = (team_name, territory)
        start = cursor.get(key, 0)
        for step in range(len(group)):
            idx = (start + step) % len(group)
            owner = group[idx]
            if load.get(owner, 0) < team.capacity:
                load[owner] = load.get(owner, 0) + 1
                cursor[key] = idx + 1
                result.assignments.append(Assignment(company_id=c.company_id, owner=owner))
                break
        else:
            result.unrouted.append(Unrouted(company_id=c.company_id, reason="team_full"))

    return result
