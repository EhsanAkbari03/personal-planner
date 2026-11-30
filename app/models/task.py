from dataclasses import dataclass
from datetime import datetime


VALID_CATEGORIES = {
    "sports_health",
    "study_learning",
    "work_career",
    "shopping_finance",
    "fun_social",
    "family_relations",
    "home_chores",
    "rest_sleep",
    "goals_habits",
    "appointments_events",
    "travel_commute",
    "other_general",
}

CATEGORY_ALIASES = {
    "fitness": "sports_health",
    "sport": "sports_health",
    "sports": "sports_health",
    "health": "sports_health",
    "gym": "sports_health",
    "education": "study_learning",
    "study": "study_learning",
    "learning": "study_learning",
    "work": "work_career",
    "work_projects": "work_career",
    "career": "work_career",
    "shopping": "shopping_finance",
    "finance": "shopping_finance",
    "fun": "fun_social",
    "entertainment": "fun_social",
    "social": "fun_social",
    "family": "family_relations",
    "family_relationships": "family_relations",
    "personal": "family_relations",
    "home": "home_chores",
    "chores": "home_chores",
    "rest": "rest_sleep",
    "sleep": "rest_sleep",
    "routines_goals": "goals_habits",
    "routine": "goals_habits",
    "goals": "goals_habits",
    "habits": "goals_habits",
    "habit": "goals_habits",
    "appointments": "appointments_events",
    "events": "appointments_events",
    "travel": "travel_commute",
    "commute": "travel_commute",
    "other": "other_general",
    "general": "other_general",
}


def normalize_category(category: str | None, default: str = "other_general") -> str:
    if not category or not category.strip():
        return default
    clean = category.strip().lower()
    if clean in VALID_CATEGORIES:
        return clean
    if clean in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[clean]
    return default


@dataclass
class Task:
    id: int | None
    user_id: int
    title: str
    description: str | None
    start_at: datetime
    end_at: datetime | None
    priority: int
    status: str
    category: str = "other_general"
