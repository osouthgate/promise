"""In-memory task assignment for the pilot."""


class TaskBoard:
    def __init__(self, members):
        self.members = set(members)
        self.tasks = {}
        self.assignments = {}

    def create(self, title, owner):
        self.tasks[title] = owner

    def assign(self, title, actor, assignee):
        if self.tasks[title] != actor:
            return "Only the task owner can assign it"
        if assignee not in self.members:
            return "Assignee must be a team member"
        self.assignments[title] = (assignee, actor)
        return "Assigned"

    def task_details(self, title):
        return {"title": title, "assignee": self.assignments.get(title, (None,))[0]}

    def render_task_list(self, member):
        entries = [
            f"{title} (from {actor})"
            for title, (assignee, actor) in self.assignments.items()
            if assignee == member
        ]
        return "\n".join([f"{member}'s tasks", *entries])
