Feature: Assignment
  Giving a task to one person, so they know it is theirs.

  @CAP-1
  Rule: Assign a task to a teammate
    # Status: draft

    @CAP-1.a
    Scenario: The new assignee is told
      # Altitude: perception
      Given Ana owns a task
      When she assigns it to Ben
      Then Ben sees the task in his list with Ana's name on it

    @CAP-1.b
    Scenario: Only a member can be assigned
      # Altitude: response
      Given Ana owns a task
      When she tries to assign it to someone outside the team
      Then the task stays unassigned and Ana is told why
