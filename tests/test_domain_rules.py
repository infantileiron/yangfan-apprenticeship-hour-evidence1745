from unittest import TestCase
from service.domain import credited_intervals

from .support import CaseFixture


class CreditedTime(CaseFixture, TestCase):
    def question_with(self, **fields):
        return self.call(self.search, self.request | {"query": self.request["query"] | fields})["conclusion"]

    def test_overlapping_signatures_never_multiply_duration(self):
        self.opening()
        first = self.evidence[0]
        self.publish([first | {"source": "additional-signature", "body": first["body"] | {"mentor": "julia"}}])
        self.assertEqual(self.question_with()["minutes"], 85)

    def test_narrowing_mentor_includes_its_own_correction(self):
        self.opening()
        answer = self.question_with(mentors=["pately"])
        self.assertEqual(answer["intervals"], [[0, 60]])
        self.assertEqual(answer["shortfall"], 5)

    def test_coverage_touching_query_boundary_is_not_returned(self):
        self.opening()
        answer = self.question_with(start=100, end=160, required_minutes=10)
        self.assertEqual(answer["minutes"], 0)
        self.assertEqual(answer["shortfall"], 10)

    def test_gap_report_identifies_uncertified_parts_of_day(self):
        self.opening()
        gaps = self.call("find-apprentice-evidence-gaps", self.request)
        self.assertEqual(gaps["gaps"], [[60, 75], [100, 160]])
        self.assertEqual(gaps["uncovered_minutes"], 75)

    def test_mentor_report_keeps_signatures_separate(self):
        self.opening()
        rows = self.call("review-mentor-minutes", self.request)["mentors"]
        self.assertEqual(rows, [{"mentor": "julie", "minutes": 50}, {"mentor": "pately", "minutes": 60}])

    def test_evidence_cannot_span_more_than_a_shift(self):
        with self.assertRaises(ValueError):
            credited_intervals.validate(self.evidence[0]["body"] | {"end": 721})
