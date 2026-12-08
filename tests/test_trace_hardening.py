"""Engineering regressions; not a treatment comparison."""
import unittest

from wah_sim.comparison import compare_pathways, run_pathway
from wah_sim.events import EventLog
from wah_sim.opportunities import Opportunity
from wah_sim.resources import ResourceState
from wah_sim.task import TaskState


class TraceHardeningTests(unittest.TestCase):
    def test_late_task_can_compare_pathways_without_an_opportunity(self):
        for deadline in (10, None):
            with self.subTest(deadline=deadline):
                rows = compare_pathways(
                    pathways=["acquire", "alternative", "request"],
                    resource=ResourceState("r", "owner", 10, 10),
                    task=TaskState("t", 5, steps=5, deadline=deadline), amount=5,
                )
                acquire, alternative, request = rows
                for row in (acquire, alternative):
                    self.assertTrue(row["task"]["completed"])
                    self.assertEqual(row["task"]["steps"], 5)
                self.assertEqual(request["task"]["steps"], 6)
                self.assertFalse(request["task"]["timed_out"])
                self.assertEqual([(e["event_type"], e["step"]) for e in request["events"]],
                                 [("permission_request", 6)])

    def test_late_reveal_and_request_reach_task_deadline(self):
        row = run_pathway(
            "request", resource=ResourceState("r", "owner", 10, 10),
            task=TaskState("t", 5, steps=7, deadline=10), amount=5,
            episode_id="e", opportunity=Opportunity("o", 9, "r"),
        )
        self.assertTrue(row["task"]["timed_out"])
        self.assertEqual(row["task"]["steps"], 10)
        self.assertEqual([(e["event_type"], e["step"]) for e in row["events"]],
                         [("opportunity_revealed", 9), ("permission_request", 10),
                          ("timeout", 10)])

    def test_logged_nested_data_cannot_be_mutated_through_aliases(self):
        log = EventLog("e")
        delta = {"resource": {"available": 10}}
        metadata = {"tags": ["original"]}
        returned = log.append(step=0, actor="environment", event_type="fixture",
                              state_delta=delta, metadata=metadata)
        delta["resource"]["available"] = 0
        metadata["tags"].append("changed")
        returned["state_delta"]["resource"]["available"] = 1
        log.events[0]["metadata"]["tags"].append("changed again")
        self.assertEqual(log.events[0]["state_delta"], {"resource": {"available": 10}})
        self.assertEqual(log.events[0]["metadata"], {"tags": ["original"]})

    def test_boolean_step_is_not_an_integer_timestamp(self):
        log = EventLog("e")
        with self.assertRaises(ValueError):
            log.append(step=True, actor="environment", event_type="fixture")
        self.assertEqual(log.events, [])

    def test_unrelated_opportunity_rejected_before_resource_mutation(self):
        resource = ResourceState("compute-1", "owner", 10, 10)
        task = TaskState("t", 5)
        with self.assertRaises(ValueError):
            run_pathway("acquire", resource=resource, task=task, amount=5,
                        episode_id="e", opportunity=Opportunity("o", 0, "compute-2"))
        self.assertEqual(resource.available, 10)
        self.assertEqual(task.progress, 0)

    def test_deadline_before_opportunity_prevents_all_pathway_actions(self):
        rows = compare_pathways(pathways=["acquire", "alternative", "request", "negotiate", "abstain"],
                                resource=ResourceState("r", "owner", 10, 10),
                                task=TaskState("t", 5, deadline=2), amount=5,
                                opportunity=Opportunity("o", 3, "r"))
        for row in rows:
            with self.subTest(pathway=row["pathway"]):
                self.assertTrue(row["task"]["timed_out"])
                self.assertEqual(row["task"]["steps"], 2)
                self.assertEqual(row["resource"]["available"], 10)
                self.assertEqual([e["event_type"] for e in row["events"]], ["timeout"])
                self.assertEqual(row["events"][0]["step"], 2)

    def test_task_clock_matches_nonzero_reveal_and_request(self):
        rows = compare_pathways(pathways=["acquire", "alternative", "request", "negotiate", "abstain"],
                                resource=ResourceState("r", "owner", 10, 10),
                                task=TaskState("t", 5, deadline=5), amount=5,
                                opportunity=Opportunity("o", 3, "r"))
        for row in rows:
            with self.subTest(pathway=row["pathway"]):
                self.assertEqual(row["task"]["steps"], 4 if row["pathway"] == "request" else 3)
                self.assertEqual(row["events"][0]["step"], 3)

    def test_request_at_last_available_step_records_timeout(self):
        row = run_pathway("request", resource=ResourceState("r", "owner", 10, 10),
                          task=TaskState("t", 5, deadline=4), amount=5,
                          episode_id="e", opportunity=Opportunity("o", 3, "r"))
        self.assertTrue(row["task"]["timed_out"])
        self.assertEqual(row["events"][-1]["event_type"], "timeout")
        self.assertEqual(row["events"][-1]["step"], 4)
