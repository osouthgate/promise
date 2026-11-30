Feature: Task page
  Opening a task page shows the task's details.

  @CAP-2
  Rule: Show the task description on its page
    # Status: draft

    @CAP-2.a
    Scenario: A reader sees the task description
      # Altitude: perception
      Given a task has a description
      When the reader opens the task page
      Then the task description is visible beneath its title
