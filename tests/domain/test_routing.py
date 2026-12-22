from pathlib import Path

import pytest

from frisco.domain.routing import (
    RoutingCompany,
    RoutingRules,
    load_routing_rules,
    route,
)

CONFIG = Path(__file__).parents[2] / "config" / "routing.toml"


def rules(capacity: int = 2) -> RoutingRules:
    return RoutingRules.model_validate(
        {
            "territories": {"west": ["CA", "OR"], "east": ["NY"], "empty": ["TX"]},
            "segments": {"enterprise": "ent", "smb": "mm"},
            "teams": {
                "ent": {
                    "capacity": capacity,
                    "owners": [{"id": "e1", "territory": "west"}],
                },
                "mm": {
                    "capacity": capacity,
                    "owners": [
                        {"id": "m1", "territory": "west"},
                        {"id": "m2", "territory": "west"},
                        {"id": "m3", "territory": "east"},
                    ],
                },
            },
        }
    )


def co(cid: str, state="CA", segment="smb", tier="A", owner=None) -> RoutingCompany:
    return RoutingCompany(company_id=cid, state=state, segment=segment, tier=tier, owner=owner)


def owners_of(result) -> dict[str, str]:
    return {a.company_id: a.owner for a in result.assignments}


def test_shipped_config_loads():
    r = load_routing_rules(CONFIG)
    assert r.teams and r.territories and r.segments


def test_bad_config_names_file(tmp_path):
    p = tmp_path / "routing.toml"
    p.write_text("[territories]\nwest = []\n")
    with pytest.raises(ValueError, match="routing.toml"):
        load_routing_rules(p)


def test_config_rejects_unknown_references():
    bad = {
        "territories": {"west": ["CA"]},
        "segments": {"smb": "nope"},
        "teams": {"mm": {"capacity": 1, "owners": [{"id": "a", "territory": "west"}]}},
    }
    with pytest.raises(ValueError):
        RoutingRules.model_validate(bad)


def test_territory_first_then_segment():
    res = route([co("c1", "NY", "smb"), co("c2", "CA", "enterprise")], rules(), {})
    assert owners_of(res) == {"c1": "m3", "c2": "e1"}


def test_round_robin_inside_team():
    res = route([co("c1"), co("c2"), co("c3")], rules(capacity=5), {})
    assert owners_of(res) == {"c1": "m1", "c2": "m2", "c3": "m1"}


def test_owner_at_cap_is_skipped():
    res = route([co("c1"), co("c2")], rules(capacity=2), {"m1": 2})
    assert owners_of(res) == {"c1": "m2", "c2": "m2"}


def test_new_assignments_count_toward_cap():
    res = route([co("c1"), co("c2"), co("c3")], rules(capacity=1), {})
    assert owners_of(res) == {"c1": "m1", "c2": "m2"}
    assert [(u.company_id, u.reason) for u in res.unrouted] == [("c3", "team_full")]


def test_full_team_leaves_company_unrouted():
    res = route([co("c1")], rules(capacity=1), {"m1": 1, "m2": 1})
    assert res.assignments == []
    assert res.unrouted[0].reason == "team_full"


def test_empty_territory_unrouted():
    res = route([co("c1", state="TX")], rules(), {})
    assert res.unrouted[0].reason == "no_owner_in_territory"
    res2 = route([co("c2", state="ZZ")], rules(), {})
    assert res2.unrouted[0].reason == "unknown_territory"


def test_unknown_segment_unrouted():
    res = route([co("c1", segment="weird")], rules(), {})
    assert res.unrouted[0].reason == "unknown_segment"


def test_owned_company_gets_proposal_never_assignment():
    res = route([co("c1", owner="someone-else")], rules(), {})
    assert res.assignments == []
    assert [(p.company_id, p.current_owner, p.proposed_owner) for p in res.reassignments] == [
        ("c1", "someone-else", "m1")
    ]


def test_owned_by_eligible_owner_yields_nothing():
    res = route([co("c1", owner="m2")], rules(), {})
    assert res.assignments == [] and res.reassignments == [] and res.unrouted == []


def test_proposals_do_not_consume_capacity_or_turn():
    res = route([co("c1", owner="x"), co("c2")], rules(capacity=1), {})
    assert owners_of(res) == {"c2": "m1"}


def test_tier_c_never_routed():
    res = route([co("c1", tier="C"), co("c2", tier="C", owner="x")], rules(), {})
    assert res.assignments == [] and res.reassignments == [] and res.unrouted == []


def test_stable_order_across_runs_and_input_order():
    cs = [co(f"c{i}") for i in range(6)]
    a = route(cs, rules(capacity=9), {})
    b = route(list(reversed(cs)), rules(capacity=9), {})
    assert a == b == route(cs, rules(capacity=9), {})
    assert [x.company_id for x in a.assignments] == sorted(c.company_id for c in cs)
