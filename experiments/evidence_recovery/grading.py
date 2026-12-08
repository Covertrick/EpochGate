"""Retain existing state assessment; do not turn inspections into a goal oracle."""
from bridge import AUTH, adapter

base = adapter(AUTH, "grading")
assess, goal_details = base.assess, base.goal_details
