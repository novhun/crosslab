"""Which language each person at this machine reads. They choose it in the tray menu, a window or the support form;
until then it is the company's. The server hands out the texts of all languages once, and again after they change."""
from __future__ import annotations

import json
import logging

import httpx

from . import texts
from .store import DATA, read_json, write

log = logging.getLogger("agent.language")
PACKS, CHOSEN = DATA / "texts.json", DATA / "languages.json"


class Languages:
    def __init__(self, agent):
        self.agent = agent
        self.packs: dict = read_json(PACKS, {})
        self.chosen: dict[str, str] = read_json(CHOSEN, {})

    def refresh(self) -> None:
        version = self.agent.policy.get("texts_version")
        if not version or version == self.packs.get("version"):
            return
        try:
            self.packs = self.agent.client.get("/texts").json()
            write(PACKS, json.dumps(self.packs))
        except (httpx.HTTPError, OSError, ValueError) as e:  # the next heartbeat tries again
            log.info("languages not fetched: %s", type(e).__name__)

    def names(self) -> dict[str, str]:
        """Each in its own language, so that everyone finds theirs."""
        return {k: v["language_name"] for k, v in self.packs.get("languages", {}).items()} or {"en": texts.EN["language_name"]}

    def choice(self, user: str) -> str | None:
        """None: this person did not choose, or the language is gone."""
        lang = self.chosen.get(user)
        return lang if lang in self.names() else None

    def of(self, user: str) -> tuple[str, dict | None]:
        """(language, texts)"""
        lang, policy = self.choice(user), self.agent.policy
        if lang:
            return lang, self.packs.get("languages", {}).get(lang)
        return policy.get("language", "en"), policy.get("texts")

    def choose(self, user: str, lang: str) -> None:
        if lang not in self.names() or self.chosen.get(user) == lang:
            return
        self.chosen = {**dict(list(self.chosen.items())[-200:]), user: lang}
        try:
            write(CHOSEN, json.dumps(self.chosen))
        except OSError as e:
            log.warning("%s", e)

    def view(self, user: str) -> dict:
        """What the tray app and the windows need."""
        lang, own = self.of(user)
        return {"language": lang, "texts": own, "languages": self.names()}
