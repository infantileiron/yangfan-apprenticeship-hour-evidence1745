from unittest import TestCase
from service.domain import shift_ledger

from .support import CaseFixture


class IntakeHistory(CaseFixture, TestCase):
    def test_make_snapshot_idempotent(self):
        row = self.evidence[0]
        self.assertTrue(self.call("publish-evidence", row)["changed"])
        self.assertFalse(self.call("publish-evidence", row)["changed"])

    def test_revision_cannot_differ_for_same_source_and_epoch(self):
        row = self.evidence[0]
        self.call("publish-evidence", row)
        code = self.reject(409, "publish-evidence", row | {"title": "Other label"})
        self.assertEqual(code, "evidence_conflict")

    def test_cannot_skip_revision(self):
        row = self.evidence[0]
        self.call("publish-evidence", row)
        self.assertEqual(self.reject(409, "publish-evidence", row | {"revision": 3}), "revision_sequence")

    def test_query_uses_versions_received_by_reference_time(self):
        row = self.evidence[0]
        self.call("publish-evidence", row)
        self.call("publish-evidence", row | {"revision": 2, "received": 30, "title": "Amended title"})
        values = [self.call("dossier-inventory", {"topic": row["topic"], "at": moment})
                  for moment in (25, 30)]
        self.assertEqual([value["highest_revision"] for value in values], [1, 2])

    def test_withdrawal_changes_visibility_but_leaves_history(self):
        row = self.evidence[0]
        self.call("publish-evidence", row)
        self.call("withdraw-evidence", {"source": row["source"], "revision": 2, "received": 36})
        self.assertEqual(self.call("dossier-inventory", {"topic": row["topic"], "at": 36})["active_sources"], 0)
        history = self.call("evidence-history", {"source": row["source"]})
        self.assertEqual([record["withdrawal"] for record in history["versions"]], [1, 0])

    def test_business_scalar_values_reject_booleans_and_empty_titles(self):
        for value in (False, -1):
            with self.assertRaises(ValueError):
                shift_ledger.integer(value)
        self.reject(422, "publish-evidence", self.evidence[0] | {"title": "  "})

    def test_expiring_correction_does_not_resurrect_superseded_body(self):
        row = self.evidence[0]
        self.call("publish-evidence", row)
        self.call("publish-evidence", row | {"revision": 2, "received": 29, "expires": 30})
        self.assertEqual(self.call("dossier-inventory", {"topic": row["topic"], "at": 30})["active_sources"], 0)
