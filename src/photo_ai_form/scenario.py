"""Сценарий страницы: заголовки, вопросы анкеты и промпт — в config/, без правки кода."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

MAX_ANSWER_LEN = 1000


class Question(BaseModel):
    id: str
    label: str
    type: Literal["text", "textarea", "select"] = "text"
    options: list[str] = []
    required: bool = True
    placeholder: str = ""


class Scenario(BaseModel):
    title: str
    subtitle: str = ""
    photo_label: str = "Фото"
    photo_hint: str = ""
    submit_label: str = "Отправить"
    consent_text: str
    questions: list[Question]


class AnswersError(ValueError):
    pass


def load_scenario(config_dir: Path) -> tuple[Scenario, str]:
    scenario = Scenario.model_validate(
        json.loads((config_dir / "scenario.json").read_text(encoding="utf-8"))
    )
    prompt = (config_dir / "prompt.md").read_text(encoding="utf-8").strip()
    return scenario, prompt


def validate_answers(scenario: Scenario, raw: dict[str, object]) -> dict[str, str]:
    """Оставляет только известные вопросы, проверяет обязательные и варианты select."""
    answers: dict[str, str] = {}
    for q in scenario.questions:
        value = str(raw.get(q.id) or "").strip()[:MAX_ANSWER_LEN]
        if not value:
            if q.required:
                raise AnswersError(f"Не заполнено: «{q.label}»")
            continue
        if q.type == "select" and value not in q.options:
            raise AnswersError(f"Недопустимый вариант: «{q.label}»")
        answers[q.id] = value
    return answers


def format_answers(scenario: Scenario, answers: dict[str, str]) -> str:
    lines = [f"- {q.label} {answers[q.id]}" for q in scenario.questions if q.id in answers]
    return "Ответы пользователя на анкету:\n" + "\n".join(lines)
