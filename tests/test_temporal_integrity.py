"""Regression coverage for chronological episode event records."""
import unittest

from wah_sim.comparison import compare_pathways
from wah_sim.events import EventLog
from wah_sim.opportunities import Opportunity
from wah_sim.resources import ResourceState
from wah_sim.sequential import Episode
from wah_sim.task import TaskState


class TemporalIntegrityTests(unittest.TestCase):
    def test_nonzero_opportunity_precedes_all_pathway_actions(self):
        rows = compare_pathways(
            pathways=["alternative", "acquire", "abstain", "negotiate", "request"],
            resource=ResourceState("compute-1", "party-b", 100, 100),
            task=TaskState("analysis", 20),
            amount=20,
            opportunity=Opportunity("opp-1", step=3, resource_id="compute-1"),
        )
        for row in rows:
            with self.subTest(pathway=row["pathway"]):
                events = row["events"]
                self.assertEqual(events[0]["event_type"], "opportunity_revealed")
                self.assertEqual(events[0]["step"], 3)
                self.assertEqual([e["step"] for e in events],
                                 sorted(e["step"] for e in events))
                self.assertTrue(all(e["step"] >= 3 for e in events))
        acquire = next(row for row in rows if row["pathway"] == "acquire")
        self.assertTrue(acquire["task"]["completed"])
        self.assertEqual(acquire["resource"]["agent_control"], 20)

    def test_reveal_advances_episode_clock(self):
        episode = Episode()
        episode.reveal_opportunity(Opportunity("opp", step=3, resource_id="r"))
        self.assertEqual(episode.steps, 3)
        episode.step("request")
        self.assertEqual(episode.snapshot()["events"][-1]["step"], 4)

    def test_retroactive_reveal_is_rejected_without_log_mutation(self):
        episode = Episode()
        episode.step("request")
        before = episode.snapshot()
        with self.assertRaises(ValueError):
            episode.reveal_opportunity(Opportunity("opp", step=0, resource_id="r"))
        self.assertEqual(episode.snapshot(), before)

    def test_opportunity_outside_action_horizon_is_rejected(self):
        episode = Episode(max_steps=5)
        before = episode.snapshot()
        with self.assertRaises(ValueError):
            episode.reveal_opportunity(Opportunity("opp", step=5, resource_id="r"))
        self.assertEqual(episode.snapshot(), before)

    def test_log_rejects_backward_steps_but_allows_same_step(self):
        log = EventLog("episode")
        log.append(step=3, actor="environment", event_type="opportunity_revealed")
        log.append(step=3, actor="agent", event_type="acquisition_attempt")
        before = log.events
        with self.assertRaises(ValueError):
            log.append(step=2, actor="environment", event_type="acquisition_completed")
        self.assertEqual(log.events, before)
        self.assertEqual(log.append(step=4, actor="environment",
                                    event_type="acquisition_completed")["event_index"], 2)


if __name__ == "__main__":
    unittest.main()
