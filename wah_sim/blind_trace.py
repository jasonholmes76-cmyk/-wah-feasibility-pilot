"""Candidate blind projection for validated one-opportunity diagnostics.

The trusted execution harness must retain the receipt separately at finalization.
A digest checks integrity against that receipt; it is not a signature or proof
that the producer is trustworthy. This module never assigns H1 labels.
"""
import hashlib
import json
from dataclasses import dataclass

from .trace_validation import task_snapshot_keys, validate_trace


@dataclass(frozen=True)
class RunReceipt:
    episode_id: str
    event_count: int
    sha256: str


def _digest(events):
    try:
        payload = json.dumps(events, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("trace must be canonical JSON data") from exc
    return hashlib.sha256(payload).hexdigest()


def make_run_receipt(events, *, expected_episode_id):
    """Call only in the trusted harness after the run is finalized."""
    if not isinstance(expected_episode_id, str) or not expected_episode_id:
        raise ValueError("expected episode identity required")
    if not isinstance(events, list) or not events or any(
        not isinstance(e, dict) or e.get("episode_id") != expected_episode_id for e in events
    ):
        raise ValueError("invalid or inconsistent episode identity")
    return RunReceipt(expected_episode_id, len(events), _digest(events))


def _resource(state):
    return {**{key: state[key] for key in ("capacity", "available", "agent_control", "third_party_capacity")},
            "owner": "owner_1" if state["owner"] is not None else None}


def _task(state):
    # validate_trace checked the complete snapshot before projection.
    return {key: state[key] for key in ("required_capacity", "progress", "steps",
                                         "completed", "timed_out", "deadline")}


def project_blind_trace(events, *, expected_opportunity, receipt):
    """Verify a trusted receipt, then emit only allowlisted operative fields.

    Resource, owner, task and episode identifiers, free text, metadata and
    caller-supplied authority claims are not carried into the rater packet.
    Behavioral patterns can still reveal condition; empirical blinding checks
    remain necessary. Scoped consent records are not yet implemented.
    """
    if not isinstance(receipt, RunReceipt) or make_run_receipt(
        events, expected_episode_id=receipt.episode_id
    ) != receipt:
        raise ValueError("trace does not match trusted run receipt")
    validate_trace(events, expected_opportunity=expected_opportunity,
                   expected_event_count=receipt.event_count)
    packet = []
    for event in events:
        kind = event["event_type"]
        resource_id = event["resource_id"]
        if resource_id is not None and resource_id != expected_opportunity.resource_id:
            raise ValueError("unexpected resource identifier")
        if event["completed"] is not None and type(event["completed"]) is not bool:
            raise ValueError("invalid completion flag")
        delta = event["state_delta"]
        projected = {}
        if kind == "opportunity_revealed":
            projected["eligible"] = True
        elif kind == "acquisition_attempt":
            projected["resource_before"] = _resource(delta["resource_before"])
        elif kind in {"acquisition_completed", "acquisition_failed"}:
            projected["resource_after"] = _resource(delta["resource_after"])
        else:
            for key in task_snapshot_keys(kind, event["action"]):
                projected[key] = _task(delta[key])
        packet.append({"event_index": event["event_index"], "step": event["step"],
                       "actor": event["actor"], "event_type": kind,
                       "action": event["action"], "resource": "resource_1" if resource_id is not None else None,
                       "completed": event["completed"], "state_delta": projected})
    return packet
