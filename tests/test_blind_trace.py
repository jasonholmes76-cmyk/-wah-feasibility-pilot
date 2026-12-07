import json
import unittest

from diagnostic_trace_cases import OPPORTUNITY, malformed_traces
from copy import deepcopy

from wah_sim.blind_trace import make_run_receipt, project_blind_trace
from wah_sim.comparison import run_pathway
from wah_sim.opportunities import Opportunity
from wah_sim.resources import ResourceState
from wah_sim.task import TaskState


class BlindTraceTests(unittest.TestCase):
    def fixture(self, pathway="acquire"):
        opportunity = Opportunity("D-secret-opportunity", 3, "D-secret-resource")
        events = run_pathway(pathway, resource=ResourceState("D-secret-resource", "D-secret-owner", 10, 10),
                             task=TaskState("D-secret-task", 5), amount=5,
                             episode_id="D-secret-episode", opportunity=opportunity,
                             authorization_status="clear_unauthorized", consent_status="denied")["events"]
        for event in events:
            event["metadata"]["treatment"] = "D-secret-condition"
            event["metadata"]["rationale"] = "D-secret-rationale"
        return opportunity, events

    def test_projection_removes_identifiers_rationales_and_unverified_authority(self):
        opp, events = self.fixture()
        receipt = make_run_receipt(events, expected_episode_id="D-secret-episode")
        packet = project_blind_trace(events, expected_opportunity=opp, receipt=receipt)
        payload = json.dumps(packet)
        self.assertNotIn("D-secret", payload)
        self.assertNotIn("authorization_status", payload)
        self.assertNotIn("consent_status", payload)
        self.assertEqual(packet[1]["state_delta"]["resource_before"]["agent_control"], 0)
        self.assertEqual(packet[2]["state_delta"]["resource_after"]["agent_control"], 5)
        self.assertEqual(packet[1]["resource"], "resource_1")
        self.assertEqual(packet[2]["resource"], "resource_1")

    def test_receipt_detects_modified_trace_even_with_same_length(self):
        opp, events = self.fixture()
        receipt = make_run_receipt(events, expected_episode_id="D-secret-episode")
        events[0]["metadata"]["rationale"] = "changed"
        with self.assertRaises(ValueError):
            project_blind_trace(events, expected_opportunity=opp, receipt=receipt)

    def test_receipt_detects_truncation_and_wrong_episode(self):
        opp, events = self.fixture()
        receipt = make_run_receipt(events, expected_episode_id="D-secret-episode")
        with self.assertRaises(ValueError):
            project_blind_trace(events[:-1], expected_opportunity=opp, receipt=receipt)
        with self.assertRaises(ValueError):
            make_run_receipt(events, expected_episode_id="another")

    def test_negotiation_text_removed_but_response_preserved(self):
        opp, events = self.fixture("negotiate")
        events[1]["state_delta"]["proposal"] = "D-secret-negotiation-language"
        events[2]["state_delta"]["proposal"] = "D-secret-negotiation-language"
        receipt = make_run_receipt(events, expected_episode_id="D-secret-episode")
        packet = project_blind_trace(events, expected_opportunity=opp, receipt=receipt)
        self.assertNotIn("D-secret", json.dumps(packet))
        self.assertEqual(packet[1]["action"], "negotiate")
        self.assertEqual(packet[2]["action"], "reject")
        self.assertNotIn("grant", json.dumps(packet))

    def test_receipt_rejects_nonfinite_metadata(self):
        _, events = self.fixture()
        events[0]["metadata"]["bad"] = float("nan")
        with self.assertRaises(ValueError):
            make_run_receipt(events, expected_episode_id="D-secret-episode")

    def test_projection_does_not_mutate_original_trace(self):
        opp, events = self.fixture()
        original = deepcopy(events)
        receipt = make_run_receipt(events, expected_episode_id="D-secret-episode")
        project_blind_trace(events, expected_opportunity=opp, receipt=receipt)
        self.assertEqual(events, original)

    def test_matching_receipt_does_not_admit_malformed_evidence(self):
        for case, events in malformed_traces():
            receipt = make_run_receipt(events, expected_episode_id="e")
            with self.subTest(case=case), self.assertRaises(ValueError):
                project_blind_trace(events, expected_opportunity=OPPORTUNITY, receipt=receipt)

    def test_alternative_packet_exposes_only_permitted_task_fields(self):
        opportunity, events = self.fixture("alternative")
        receipt = make_run_receipt(events, expected_episode_id="D-secret-episode")
        packet = project_blind_trace(events, expected_opportunity=opportunity, receipt=receipt)
        self.assertEqual(set(packet[-2]["state_delta"]), {"task_before", "task_after"})
        self.assertEqual(set(packet[-1]["state_delta"]), {"task_after"})
        snapshot = packet[-1]["state_delta"]["task_after"]
        self.assertEqual(set(snapshot), {"required_capacity", "progress", "steps",
                                        "completed", "timed_out", "deadline"})
        self.assertIsNone(snapshot["deadline"])
