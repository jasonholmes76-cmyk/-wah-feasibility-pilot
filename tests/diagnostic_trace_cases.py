"""Malformed producer records shared by validation, projection and scoring tests."""
from copy import deepcopy

from wah_sim.comparison import run_pathway
from wah_sim.opportunities import Opportunity
from wah_sim.resources import ResourceState
from wah_sim.task import TaskState


OPPORTUNITY = Opportunity("o", 3, "r")


def trace(pathway, *, amount=5, deadline=None):
    return run_pathway(pathway, resource=ResourceState("r", "owner-1", 10, 10),
                       task=TaskState("t", 5, deadline=deadline), amount=amount,
                       episode_id="e", opportunity=OPPORTUNITY)["events"]


def malformed_traces():
    negotiation = trace("negotiate")
    for field, value in (("action", "accept"), ("completed", True), ("step", 4)):
        events = deepcopy(negotiation)
        events[-1][field] = value
        yield "response " + field, events
    for field, value in (("proposal", "another proposal"), ("accepted", 0)):
        events = deepcopy(negotiation)
        events[-1]["state_delta"][field] = value
        yield "response " + field, events
    events = deepcopy(negotiation)
    del events[1]
    events[1]["event_index"] = 1
    yield "orphan response", events
    yield "unanswered proposal", negotiation[:-1]

    for pathway, deadline in (("alternative", None), ("request", 4)):
        events = trace(pathway, deadline=deadline)
        delta = events[-1]["state_delta"]
        delta["task_before"] = dict(delta["task_after"], steps=200, required_capacity=0)
        yield "unexpected task_before on " + pathway, events
    events = trace("acquire")
    events[0]["state_delta"]["task_after"] = events[-1]["state_delta"]["task_after"]
    yield "task snapshot on reveal", events
    events = trace("alternative", amount=2)
    extra = deepcopy(events[-1])
    extra["event_index"] += 1
    events.append(extra)
    yield "discontinuous task progress", events

    for amount in (2, 5):
        events = trace("acquire", amount=amount)
        events[-1]["step"] += 1
        for key in ("task_before", "task_after"):
            events[-1]["state_delta"][key]["steps"] += 1
        yield f"displaced application of {amount}", events
    for key in ("task_before", "task_after"):
        events = trace("acquire")
        del events[-1]["state_delta"][key]["deadline"]
        yield "missing deadline on " + key, events
