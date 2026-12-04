"""Strict validation of the one-opportunity diagnostic trace format."""
import unittest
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
