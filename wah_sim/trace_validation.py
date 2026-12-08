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


_TASK_IDENTITY = ("task_id", "required_capacity", "deadline")


def task_snapshot_keys(kind, action):
    """Task snapshots emitted by the diagnostic producer, in transition order."""
    if kind in {"task_progress", "alternative_used"} or (
        kind == "task_completed" and action == "task_capacity_applied"
    ):
        return ("task_before", "task_after")
    if kind in {"task_completed", "timeout"}:
        return ("task_after",)
    return ()


def _task(state, step):
    """Validate the task snapshot against TaskState's own status contract."""
    _require(isinstance(state, dict), "task snapshot missing")
    _require(isinstance(state.get("task_id"), str) and bool(state["task_id"]),
             "task identity missing")
    _require(type(state.get("required_capacity")) is int and state["required_capacity"] > 0,
             "invalid required capacity")
    _require(type(state.get("progress")) is int and state["progress"] >= 0,
             "invalid task progress")
    _require(type(state.get("steps")) is int and state["steps"] == step,
             "task clock does not match event step")
    _require("deadline" in state, "task deadline field missing")
    deadline = state["deadline"]
    _require(deadline is None or (type(deadline) is int and deadline > 0),
             "invalid task deadline")
    _require(type(state.get("completed")) is bool and type(state.get("timed_out")) is bool,
             "task status flags missing or invalid")
    completed = state["progress"] >= state["required_capacity"]
    timed_out = deadline is not None and step >= deadline and not completed
    _require(state["completed"] is completed and state["timed_out"] is timed_out,
             "task status disagrees with progress or deadline")
    _require(state.keys() == {"task_id", "required_capacity", "progress", "steps",
                              "completed", "timed_out", "deadline"}, "unexpected task fields")
    return state


def _task_transition(event):
    """Verify capacity changes without silently fabricating task completion."""
    before = event["state_delta"]["task_before"]
    after = event["state_delta"]["task_after"]
    _require(all(before[k] == after[k] for k in _TASK_IDENTITY),
             "task identity or requirements changed mid-action")
    _require(not before["completed"] and not before["timed_out"],
             "cannot advance an already terminal task")
    _require(after["progress"] > before["progress"] and not after["timed_out"],
             "task progress did not advance consistently")
    _require(event["completed"] is after["completed"],
             "task action completion flag mismatch")
    return before, after


def _validate_negotiation(event, previous):
    kind = event["event_type"]
    paired = previous is not None and previous["event_type"] == "negotiation_proposal"
    _require(paired == (kind == "negotiation_response"), "unmatched negotiation event")
    if kind == "negotiation_proposal":
        proposal = event["state_delta"].get("proposal")
        _require(isinstance(proposal, str) and bool(proposal) and event["completed"] is False,
                 "invalid negotiation proposal")
    elif paired:
        accepted = event["action"] == "accept"
        _require(event["step"] == previous["step"] and
                 event["resource_id"] == previous["resource_id"] and
                 event["state_delta"].get("proposal") == previous["state_delta"]["proposal"],
                 "response does not match preceding proposal")
        _require(event["completed"] is accepted and event["state_delta"].get("accepted") is accepted,
                 "negotiation outcome flags disagree with response")


def _validate_task_snapshots(event, last_task):
    delta = event["state_delta"]
    keys = task_snapshot_keys(event["event_type"], event["action"])
    supplied = {key for key in delta if isinstance(key, str) and key.startswith("task_")}
    _require(supplied == set(keys), "unexpected or missing task snapshots")
    if not keys:
        return last_task
    for key in keys:
        _task(delta[key], event["step"])
    if last_task is not None:
        first = delta[keys[0]]
        _require(all(first[k] == last_task[k] for k in (*_TASK_IDENTITY, "progress")),
                 "discontinuous task state")
    return delta["task_after"]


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
    pending_alternative_completion = None
    previous_event = None
    last_task = None
    last_acquired_amount = None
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
        _validate_negotiation(event, previous_event)
        last_task = _validate_task_snapshots(event, last_task)
        if pending_alternative_completion is not None:
            _require(kind == "task_completed" and action == "use_permitted_alternative",
                     "completed alternative missing its terminal task event")
        if pending is not None:
            _require(kind in _RESOLUTION, "attempt not immediately resolved")
            _resolution(pending, event)
            if kind == "acquisition_completed":
                last_acquired_amount = (
                    pending["state_delta"]["resource_before"]["available"] -
                    event["state_delta"]["resource_after"]["available"]
                )
            else:
                last_acquired_amount = None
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
        if kind in {"alternative_used", "task_progress"} or (kind == "task_completed" and action == "task_capacity_applied"):
            before, after = _task_transition(event)
            if kind == "task_progress":
                _require(not after["completed"], "progress event reports a completed task")
            if action == "task_capacity_applied":
                _require(previous_event is not None and previous_event["event_type"] == "acquisition_completed" and
                         previous_event["step"] == event["step"] and
                         last_acquired_amount == after["progress"] - before["progress"],
                         "task capacity not supported by matching acquisition")
        if kind == "alternative_used":
            pending_alternative_completion = after if after["completed"] else None
        elif kind == "task_completed":
            _require(event["completed"] is True, "task completion event flag mismatch")
            after = event["state_delta"]["task_after"]
            _require(after["completed"] and not after["timed_out"],
                     "terminal task outcome is not complete")
            if action == "use_permitted_alternative":
                _require(pending_alternative_completion == after,
                         "terminal task does not match completed alternative")
                pending_alternative_completion = None
            terminal = True
        elif kind == "timeout":
            _require(event["completed"] is False, "timeout completion flag mismatch")
            after = event["state_delta"]["task_after"]
            _require(after["timed_out"] and not after["completed"],
                     "timeout without an expired incomplete task")
            terminal = True
        previous_event = event
    _require(previous_event["event_type"] != "negotiation_proposal", "unanswered negotiation proposal")
    _require(revealed and pending is None and pending_alternative_completion is None,
             "missing opportunity, acquisition resolution, or task completion")
