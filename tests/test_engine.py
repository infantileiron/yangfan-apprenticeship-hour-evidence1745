from unittest import TestCase
from service.domain import credited_intervals

from .support import CaseFixture


class EvidenceCase(CaseFixture, TestCase):
    def test_input_question_roundtrips_canonical_form(self):
        query = credited_intervals.normalize(self.request["query"])
        self.assertEqual(credited_intervals.normalize(query), query)

    def test_opening_produces_real_citations(self):
        answer = self.opening()
        self.assertEqual(answer["conclusion"], self.intake["initial_expect"])
        self.assertTrue(answer["citations"])
        self.assertEqual(answer["epoch"], 1)

    def test_correction_changes_search_and_excludes_previous_conclusion(self):
        answer = self.opening()
        self.call("publish-evidence", self.intake["amendment"])
        updated = self.call(self.search, self.request | {"at": 40})
        self.assertEqual(updated["conclusion"]["status"], self.intake["changed_state"])
        self.assertNotEqual(updated["evidence_digest"], answer["evidence_digest"])

    def test_irrelevant_source_does_not_invalidate(self):
        answer = self.opening()
        self.call("publish-evidence", self.evidence[0] | {"source": "other", "topic": "other-topic"})
        reread = self.call("read-dossier-answer", self.thread | {"at": 40})
        self.assertEqual(reread["evidence_digest"], answer["evidence_digest"])

    def test_hidden_matching_record_abstains_without_exposing_title(self):
        self.opening()
        self.call("publish-evidence", self.evidence[0] | {"scope": "secret", "source": "hidden"})
        answer = self.call(self.search, self.request)
        self.assertEqual(answer["conclusion"]["status"], "unverified")
        self.assertEqual(answer["citations"], [])
        self.assertNotIn("hidden", str(answer))

    def test_without_grant_search_is_rejected(self):
        self.publish()
        self.reject(403, self.search, self.request)
