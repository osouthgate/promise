import unittest

from .page import render


def covers(scenario_id):
    return lambda test: test


class TaskPageTest(unittest.TestCase):
    @covers("CAP-2.a")
    def test_description_below_title(self):
        self.assertEqual(render("Check supplies", "Count the spare pens"),
                         "Check supplies\nCount the spare pens", "The description appears below the title")
