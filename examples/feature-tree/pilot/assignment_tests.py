"""User-facing tests tagged with the scenario IDs they cover."""

import unittest

from assignment import TaskBoard


def covers(scenario_id):
    def bind(test):
        test.scenario_id = scenario_id
        return test
    return bind


class AssignmentTest(unittest.TestCase):
    def setUp(self):
        self.board = TaskBoard({"Ana", "Ben"})
        self.board.create("Write a note", owner="Ana")

    @covers("CAP-1.a")
    def test_ben_sees_a_task_assigned_by_ana(self):
        self.board.assign("Write a note", actor="Ana", assignee="Ben")
        self.assertEqual(
            self.board.render_task_list("Ben"),
            "Ben's tasks\nWrite a note (from Ana)",
            "Ben's task list must show the task and who assigned it",
        )

    @covers("CAP-1.b")
    def test_ana_is_told_why_an_outsider_cannot_be_assigned(self):
        response = self.board.assign("Write a note", actor="Ana", assignee="Cal")
        self.assertEqual(response, "Assignee must be a team member", "Ana must see the reason")
        self.assertIsNone(self.board.task_details("Write a note")["assignee"], "The task must stay unassigned")
