"""Turns an exploration into reviewable high-level test scenarios."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from crawlerama.ai import AIClient
from crawlerama.ai.prompts import SCENARIO_SYSTEM
from crawlerama.config import Settings
from crawlerama.crawler.formatting import render_crawl
from crawlerama.models import CrawlResult, Scenario


class ScenarioDraft(BaseModel):
    title: str
    feature: str
    type: Literal["positive", "negative", "edge"]
    priority: Literal["high", "medium", "low"]
    preconditions: list[str]
    steps: list[str]
    expected_result: str
    pages: list[str]


class ScenarioPlan(BaseModel):
    scenarios: list[ScenarioDraft]


class ScenarioGenerator:
    def __init__(self, ai: AIClient, settings: Settings) -> None:
        self._ai = ai
        self._settings = settings

    async def generate(self, crawl: CrawlResult) -> list[Scenario]:
        plan = await self._ai.generate(
            system=SCENARIO_SYSTEM,
            prompt=render_crawl(crawl),
            schema=ScenarioPlan,
            effort=self._settings.generation_effort,
        )
        return to_scenarios(plan, crawl)


def to_scenarios(plan: ScenarioPlan, crawl: CrawlResult) -> list[Scenario]:
    """Give the drafts their ids and drop references to pages that were never documented."""
    known_pages = {page.id for page in crawl.pages}
    return [
        Scenario(
            id=f"TS-{number:03d}",
            **draft.model_dump(exclude={"pages"}),
            pages=[page_id for page_id in draft.pages if page_id in known_pages],
        )
        for number, draft in enumerate(plan.scenarios, start=1)
    ]
