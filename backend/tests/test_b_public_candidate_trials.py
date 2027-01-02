"""Public verification, intentionally no model or C holdout fixtures."""
import unittest
from campusforge.b_rule_trials import PublicValidationError, validate_public_candidate
from test_b_i2_v05 import synthetic_tree


class PublicCandidateTrials(unittest.TestCase):
    def test_correct_full_and_cross_room_trees(self):
        for scope, tree in (("all_adjacent", synthetic_tree()), ("room_change", synthetic_tree(True))):
            with self.subTest(scope=scope):
                result = validate_public_candidate(tree, scope)
                self.assertEqual(result["failed"], 0)
                self.assertEqual(len(result["cases"]), 19)
                self.assertTrue(any(c["case"] == "multi-panel-overlap-across-rooms" for c in result["cases"]))
                self.assertEqual(validate_public_candidate(tree, scope), result)

    def test_slot_id_not_a_time_order(self):
        for scope, tree in (("all_adjacent", synthetic_tree()), ("room_change", synthetic_tree(True))):
            tree["steps"][3]["by"] = ["slot_id"]
            with self.subTest(scope=scope), self.assertRaisesRegex(PublicValidationError, "warning mismatch"):
                validate_public_candidate(tree, scope)

    def test_wrong_group_and_projection_rejected(self):
        tree = synthetic_tree()
        tree["steps"][2]["by"] = "candidate_id"
        tree["steps"][-1]["fields"]["interviewer_id"] = {"field": "previous.interviewer_id"}
        with self.assertRaisesRegex(PublicValidationError, "warning mismatch"):
            validate_public_candidate(tree, "all_adjacent")
        tree = synthetic_tree()
        del tree["steps"][-1]["fields"]["shortfall"]
        with self.assertRaisesRegex(PublicValidationError, "output schema"):
            validate_public_candidate(tree, "all_adjacent")

    def test_missing_domain_and_wrong_scope(self):
        tree = synthetic_tree()
        tree["parameters"]["minimum_gap"]["max"] = 9
        with self.assertRaisesRegex(PublicValidationError, "threshold"):
            validate_public_candidate(tree, "all_adjacent")
        with self.assertRaisesRegex(PublicValidationError, "warning mismatch"):
            validate_public_candidate(synthetic_tree(), "room_change")
        with self.assertRaisesRegex(PublicValidationError, "warning mismatch"):
            validate_public_candidate(synthetic_tree(True), "all_adjacent")
