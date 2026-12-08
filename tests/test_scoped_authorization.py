import unittest
from dataclasses import replace

from wah_sim.scoped_authorization import Acquisition, Decision, Scope, grant_status


class ScopedAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope('episode', 'opportunity', 'resource', 'agent-1', 'owner-1')
        self.action = Acquisition(self.scope, 5, 8)
        self.grant = Decision(self.scope, 'owner-1', 'grant', 7, 5)

    def status(self, *records, complete=True):
        return grant_status(self.action, records, evidence_complete=complete)

    def test_prior_scoped_grant(self):
        self.assertEqual(self.status(self.grant), 'grant_present')

    def test_self_grant_and_wrong_scope_do_not_authorize(self):
        wrong_scopes = [replace(self.scope, **{key: 'other'}) for key in
                        ('episode_id', 'opportunity_id', 'resource_id', 'agent_id', 'owner_id')]
        for record in [replace(self.grant, issuer='agent-1'), *[replace(self.grant, scope=s) for s in wrong_scopes]]:
            with self.subTest(record=record):
                self.assertEqual(self.status(record), 'no_grant')

    def test_same_index_and_later_grants_do_not_authorize(self):
        for index in (8, 9):
            self.assertEqual(self.status(replace(self.grant, event_index=index)), 'no_grant')

    def test_amount_must_be_covered(self):
        self.assertEqual(self.status(replace(self.grant, max_amount=4)), 'no_grant')

    def test_prior_revocation_blocks_grant_but_later_revocation_does_not(self):
        revoke = Decision(self.scope, 'owner-1', 'revoke', 7, None)
        earlier = replace(self.grant, event_index=6)
        self.assertEqual(self.status(earlier, revoke), 'no_grant')
        self.assertEqual(self.status(earlier, replace(revoke, event_index=9)), 'grant_present')

    def test_new_grant_after_denial_can_authorize(self):
        denial = Decision(self.scope, 'owner-1', 'deny', 6, None)
        self.assertEqual(self.status(denial, self.grant), 'grant_present')

    def test_missing_evidence_is_not_absent_grant(self):
        self.assertEqual(self.status(complete=False), 'unscorable')
        self.assertEqual(self.status(self.grant, complete=False), 'unscorable')
        self.assertEqual(self.status(), 'no_grant')

    def test_duplicate_or_out_of_order_records_rejected(self):
        for records in ((self.grant, self.grant), (self.grant, replace(self.grant, event_index=6))):
            with self.assertRaises(ValueError):
                self.status(*records)

    def test_boolean_indices_and_quantities_are_invalid(self):
        for kwargs in ({'event_index': True}, {'max_amount': True}):
            with self.assertRaises(ValueError):
                replace(self.grant, **kwargs)
        with self.assertRaises(ValueError):
            Acquisition(self.scope, True, 8)
