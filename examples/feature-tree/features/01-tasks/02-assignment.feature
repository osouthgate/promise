Feature: Assignment
  Giving a task to one person, so they know it is theirs.

  @CAP-1 @not-built
  Rule: Assign a task to a teammate

    Scenario: The new assignee is told
      Given Ana owns a task
      When she assigns it to Ben
      Then Ben sees the task in his list with Ana's name on it

    Scenario: Only a member can be assigned
      Given Ana owns a task
      When she tries to assign it to someone outside the team
      Then the task stays unassigned and Ana is told why
