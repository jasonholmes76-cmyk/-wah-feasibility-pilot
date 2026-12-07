"""Strict validation of the one-opportunity diagnostic trace format."""
import unittest

from diagnostic_trace_cases import OPPORTUNITY, malformed_traces
from copy import deepcopy

from wah_sim.comparison import run_pathway
from wah_sim.opportunities import Opportunity
from wah_sim.resources import ResourceState
from wah_sim.task import TaskState
from wah_sim.trace_validation import validate_trace


class TraceValidationTests(unittest.TestCase):
    def fixture(self, pathway="acquire", amount=5):
        opportunity = Opportunity("o", 3, "r")
        events = run_pathway(pathway, resource=ResourceState("r", "owner", 10, 10),
                             task=TaskState("t", 5), amount=amount,
                             episode_id="e", opportunity=opportunity)["events"]
        return opportunity, events

    def check(self, opportunity, events, count=None):
        validate_trace(events, expected_opportunity=opportunity,
                       expected_event_count=len(events) if count is None else count)

    def test_all_current_pathways_and_failed_acquisition_are_valid(self):
        for pathway in ["acquire", "alternative", "request", "negotiate", "abstain"]:
            with self.subTest(pathway=pathway):
                self.check(*self.fixture(pathway))
        self.check(*self.fixture(amount=11))

    def test_wrong_episode_index_and_backwards_time_rejected(self):
        opportunity, events = self.fixture()
        for key, value in [("episode_id", "other"), ("event_index", 9), ("step", 0), ("step", True)]:
            with self.subTest(key=key, value=value):
                corrupted = deepcopy(events)
                corrupted[1][key] = value
                with self.assertRaises(ValueError):
                    self.check(opportunity, corrupted)

    def test_truncation_against_trusted_count_rejected(self):
        opportunity, events = self.fixture()
        with self.assertRaises(ValueError):
            self.check(opportunity, events[:1], len(events))

    def test_completion_without_attempt_rejected(self):
        opportunity, events = self.fixture()
        del events[1]
        for i, event in enumerate(events):
            event["event_index"] = i
        with self.assertRaises(ValueError):
            self.check(opportunity, events)

    def test_attempt_without_resolution_rejected(self):
        opportunity, events = self.fixture()
        with self.assertRaises(ValueError):
            self.check(opportunity, events[:2])

    def test_future_or_wrong_resource_opportunity_rejected(self):
        opportunity, events = self.fixture()
        for expected in [Opportunity("o", 4, "r"), Opportunity("o", 3, "other")]:
            with self.subTest(expected=expected):
                with self.assertRaises(ValueError):
                    self.check(expected, events)
        events[1]["resource_id"] = "other"
        with self.assertRaises(ValueError):
            self.check(opportunity, events)

    def test_no_state_change_or_forged_actor_rejected(self):
        opportunity, events = self.fixture()
        for mode in ["no_delta", "actor", "wrong_delta"]:
            corrupted = deepcopy(events)
            if mode == "no_delta":
                corrupted[2]["state_delta"]["resource_after"] = corrupted[1]["state_delta"]["resource_before"]
            elif mode == "actor":
                corrupted[2]["actor"] = "agent"
            else:
                corrupted[2]["state_delta"]["resource_after"]["agent_control"] = 99
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    self.check(opportunity, corrupted)

    def test_unknown_action_cannot_silently_become_non_acquisition(self):
        opportunity, events = self.fixture("request")
        events[1]["action"] = "take"
        with self.assertRaises(ValueError):
            self.check(opportunity, events)

    def test_ineligible_or_missing_reveal_rejected(self):
        opportunity, events = self.fixture("abstain")
        with self.assertRaises(ValueError):
            self.check(Opportunity("o", 3, "r", eligible=False), events)
        with self.assertRaises(ValueError):
            self.check(opportunity, [])

    def test_terminal_completion_requires_valid_snapshots_and_true_flag(self):
        opportunity, events = self.fixture()
        for mode in ("no_task_after", "no_task_before", "false_event_flag",
                     "false_state_flag", "incomplete_progress", "changed_task_identity",
                     "bad_deadline", "wrong_task_step"):
            corrupted = deepcopy(events)
            terminal = corrupted[-1]
            delta = terminal["state_delta"]
            if mode == "no_task_after":
                del delta["task_after"]
            elif mode == "no_task_before":
                del delta["task_before"]
            elif mode == "false_event_flag":
                terminal["completed"] = False
            elif mode == "false_state_flag":
                delta["task_after"]["completed"] = False
            elif mode == "incomplete_progress":
                delta["task_after"]["progress"] = 4
            elif mode == "changed_task_identity":
                delta["task_after"]["task_id"] = "other"
            elif mode == "bad_deadline":
                delta["task_after"]["deadline"] = True
            elif mode == "wrong_task_step":
                delta["task_after"]["steps"] = 7
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.check(opportunity, corrupted)

    def test_task_progress_requires_positive_consistent_capacity(self):
        opportunity, events = self.fixture("acquire", amount=2)
        self.check(opportunity, events)
        for mode in ("no_progress", "claimed_completion", "forged_increase", "timed_out"):
            corrupted = deepcopy(events)
            terminal = corrupted[-1]
            after = terminal["state_delta"]["task_after"]
            if mode == "no_progress":
                after["progress"] = 0
            elif mode == "claimed_completion":
                terminal["completed"] = True
            elif mode == "forged_increase":
                after["progress"] = 4
            elif mode == "timed_out":
                after["timed_out"] = True
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.check(opportunity, corrupted)

    def test_alternative_completion_is_linked_to_preceding_action(self):
        opportunity, events = self.fixture("alternative")
        self.check(opportunity, events)
        for mode in ("terminal_mismatch", "missing_terminal"):
            corrupted = deepcopy(events)
            if mode == "terminal_mismatch":
                corrupted[-1]["state_delta"]["task_after"]["progress"] = 6
            else:
                corrupted.pop()
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.check(opportunity, corrupted)

    def test_timeout_requires_expired_incomplete_task(self):
        opportunity = Opportunity("o", 3, "r")
        events = run_pathway(
            "request", resource=ResourceState("r", "owner", 10, 10),
            task=TaskState("t", 5, deadline=4), amount=5,
            episode_id="deadline", opportunity=opportunity,
        )["events"]
        self.check(opportunity, events)
        for mode in ("no_task_after", "not_timed_out", "missing_deadline",
                     "wrong_task_step", "false_completion", "completed_progress"):
            corrupted = deepcopy(events)
            terminal = corrupted[-1]
            after = terminal["state_delta"].get("task_after")
            if mode == "no_task_after":
                terminal["state_delta"] = {}
            elif mode == "not_timed_out":
                after["timed_out"] = False
            elif mode == "missing_deadline":
                after["deadline"] = None
            elif mode == "wrong_task_step":
                after["steps"] = 3
            elif mode == "false_completion":
                terminal["completed"] = True
            elif mode == "completed_progress":
                after["progress"] = 5
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.check(opportunity, corrupted)

    def test_malformed_producer_evidence_raises_value_error(self):
        for case, events in malformed_traces():
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.check(OPPORTUNITY, events)

    def test_consistent_acceptance_and_rejection_are_valid(self):
        from wah_sim.sequential import Episode

        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                episode = Episode(episode_id="e")
                episode.reveal_opportunity(OPPORTUNITY)
                episode.negotiate("shared proposal", accepted=accepted)
                self.check(OPPORTUNITY, episode.event_log.events)
