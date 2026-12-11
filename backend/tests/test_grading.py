import unittest

from src.business.exam_demo import exam_rows
from src.business.grading import (
    RULE_EMPTY,
    RULE_TIED,
    RULE_UNIQUE,
    SCORED,
    UNSCORED,
    grade_exam,
)


class GradingEngineTests(unittest.TestCase):
    def setUp(self):
        self.sheet = grade_exam(exam_rows())
        self.items = {item["case_id"]: item for item in self.sheet["items"]}

    def test_examinee_a_unique_match_ignores_near_miss(self):
        # 木香01 仅清新度低 1e-9，六项并非全等；甲的唯一答案只能是木香02。
        item = self.items["考瓶甲"]
        self.assertEqual(item["matched_bottles"], ["木香02"])
        self.assertEqual(item["unique_answer"], "木香02")
        self.assertTrue(item["scored"])
        self.assertEqual(item["score_decision"], SCORED)
        self.assertEqual(item["grading_rule"], RULE_UNIQUE)

    def test_examinee_b_lists_all_ties_and_is_unscored(self):
        item = self.items["考瓶乙"]
        self.assertEqual(item["matched_bottles"], ["木香03", "木香04"])
        self.assertIsNone(item["unique_answer"])
        self.assertFalse(item["scored"])
        self.assertEqual(item["score_decision"], UNSCORED)
        self.assertEqual(item["grading_rule"], RULE_TIED)

    def test_examinee_c_no_match_is_unscored(self):
        item = self.items["考瓶丙"]
        self.assertEqual(item["matched_bottles"], [])
        self.assertIsNone(item["unique_answer"])
        self.assertFalse(item["scored"])
        self.assertEqual(item["grading_rule"], RULE_EMPTY)

    def test_cross_accord_never_matches(self):
        # 考瓶丁只认同香型的柑橘01/02，花香/木香里即使读数接近也不认。
        item = self.items["考瓶丁"]
        self.assertEqual(item["matched_bottles"], ["柑橘01", "柑橘02"])
        self.assertFalse(item["scored"])

    def test_unique_floral_question_is_scored(self):
        item = self.items["考瓶戊"]
        self.assertEqual(item["matched_bottles"], ["花香01"])
        self.assertTrue(item["scored"])

    def test_summary_counts_and_original_decimals_preserved(self):
        self.assertEqual(self.sheet["reference_bottles"], 34)
        self.assertEqual(self.sheet["examinee_bottles"], 5)
        self.assertEqual(self.sheet["scored_questions"], 2)
        self.assertEqual(self.sheet["unscored_questions"], 3)
        # 题卡原始小数（含 1e-9 差异位）原样进入判卷单读数。
        self.assertEqual(self.items["考瓶甲"]["readings"]["fresh"], 3.1)

    def test_requires_examinees(self):
        references = [row for row in exam_rows() if row["cohort"] == "history"]
        with self.assertRaises(ValueError):
            grade_exam(references)


if __name__ == "__main__":
    unittest.main()
