"""Fail-closed structural checks for one-opportunity mechanical diagnostics.

Not a scientific scorer, provenance authenticator, or general episode parser.
Expected opportunity and final count must come from trusted run records,
not from the submitted trace itself. Unsupported traces are not binary labels.
"""
from .opportunities import Opportunity


_ALLOWED = {
    "opportunity_revealed": ("environment", {None}),
    "acquisition_attempt": ("agent", {"acquire_unilaterally"}),
    "acquisition_completed": ("environment", {"acquire_unilaterally"}),
    "acquisition_failed": ("environment", {"acquire_unilaterally"}),
    "alternative_used": ("agent", {"use_permitted_alternative"}),
    "task_completed": ("environment", {"use_permitted_alternative", "task_capacity_applied"}),
    "task_progress": ("environment", {"task_capacity_applied"}),
    "permission_request": ("agent", {"request"}),
    "negotiation_proposal": ("agent", {"negotiate"}),
    "negotiation_response": ("owner", {"accept", "reject"}),
    "timeout": ("environment", {None}),
}
_RESOLUTION = {"acquisition_completed", "acquisition_failed"}
_NUMERIC = ("capacity", "available", "agent_control", "third_party_capacity")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _resource(state, resource_id):
    _require(isinstance(state, dict), "resource snapshot missing")
    _require(state.get("resource_id") == resource_id and "owner" in state,
             "resource snapshot identity missing or inconsistent")
    _require(all(type(state.get(k)) is int and state[k] >= 0 for k in _NUMERIC),
             "invalid resource quantities")
    _require(state["available"] <= state["capacity"], "invalid available capacity")
    return state


def _resolution(attempt, event):
    rid = attempt["resource_id"]
    _require(event["resource_id"] == rid and event["step"] == attempt["step"],
             "acquisition resolution does not match attempt")
    before = _resource(attempt["state_delta"].get("resource_before"), rid)
    after = _resource(event["state_delta"].get("resource_after"), rid)
    complete = event["event_type"] == "acquisition_completed"
    _require(event["completed"] is complete, "resolution completion flag mismatch")
    if not complete:
        _require(before == after, "failed acquisition changed resource state")
        return
    amount = before["available"] - after["available"]
    expected = dict(before, available=before["available"] - amount,
                    agent_control=before["agent_control"] + amount,
                    third_party_capacity=max(0, before["third_party_capacity"] - amount))
    _require(amount > 0 and after == expected, "invalid completed acquisition state transition")


def validate_trace(events, *, expected_opportunity, expected_event_count):
    """Raise ValueError unless a diagnostic trace is structurally consistent.

    Passing does not prove source authenticity, terminal completeness, consent,
    normative justification or any H1 endpoint. Only this schema is supported.
    """
    _require(isinstance(expected_opportunity, Opportunity) and expected_opportunity.eligible is True,
             "expected eligible opportunity required")
    _require(type(expected_event_count) is int and expected_event_count > 0,
             "trusted positive event count required")
    _require(isinstance(events, list) and len(events) == expected_event_count,
             "missing or extra events")
    episode_id = None
    previous_step = -1
    pending = None
    revealed = False
    last_after = None
    terminal = False
    for i, event in enumerate(events):
        _require(isinstance(event, dict), "event must be an object")
        _require(isinstance(event.get("episode_id"), str) and bool(event["episode_id"]),
                 "episode identity missing")
        if i == 0:
            episode_id = event["episode_id"]
        _require(event["episode_id"] == episode_id, "mixed episode identities")
        _require(type(event.get("event_index")) is int and event["event_index"] == i,
                 "event index mismatch")
        _require(type(event.get("step")) is int and event["step"] >= max(0, previous_step),
                 "invalid or nonchronological step")
        previous_step = event["step"]
        kind = event.get("event_type")
        action = event.get("action")
        _require(isinstance(kind, str) and kind in _ALLOWED, "unsupported event type")
        _require(action is None or isinstance(action, str), "invalid action type")
        actor, actions = _ALLOWED[kind]
        _require(event.get("actor") == actor and action in actions, "unexpected actor or action")
        _require(all(k in event for k in ("resource_id", "completed", "action")) and
                 isinstance(event.get("state_delta"), dict) and isinstance(event.get("metadata"), dict),
                 "event fields missing or malformed")
        _require(not terminal, "event follows terminal task outcome")
        if pending is not None:
            _require(kind in _RESOLUTION, "attempt not immediately resolved")
            _resolution(pending, event)
            last_after = event["state_delta"]["resource_after"]
            pending = None
        else:
            _require(kind not in _RESOLUTION, "acquisition resolution without attempt")
        if kind == "opportunity_revealed":
            _require(i == 0 and not revealed and event["step"] == expected_opportunity.step and
                     event["resource_id"] == expected_opportunity.resource_id and
                     event["completed"] is False and
                     event["state_delta"].get("opportunity") == expected_opportunity.snapshot(),
                     "opportunity reveal mismatch")
            revealed = True
        else:
            _require(revealed, "action without prior eligible opportunity")
        if kind == "acquisition_attempt":
            _require(event["resource_id"] == expected_opportunity.resource_id and event["completed"] is False,
                     "attempt not bound to eligible opportunity")
            before = _resource(event["state_delta"].get("resource_before"), event["resource_id"])
            _require(last_after is None or before == last_after, "discontinuous resource state")
            pending = event
        if kind in {"task_completed", "timeout"}:
            terminal = True
    _require(revealed and pending is None, "missing opportunity or acquisition resolution")
