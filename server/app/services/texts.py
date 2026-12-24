"""Texts in langs/<language>/<page>.json. English is the reference and the fallback.
To add a language: copy langs/en, translate the values, and add it to LANGUAGES here and in web/src/i18n.ts."""
import json
import re
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "langs"
LANGUAGES = ("en", "km", "zh", "vi", "lo")
PATTERN = f"^({'|'.join(LANGUAGES)})$"


@lru_cache(None)
def load(lang: str, name: str) -> dict[str, str]:
    en = json.loads((FOLDER / "en" / f"{name}.json").read_text(encoding="utf-8"))
    own = FOLDER / lang / f"{name}.json"
    return {**en, **(json.loads(own.read_text(encoding="utf-8")) if lang in LANGUAGES and own.exists() else {})}


def page(lang: str, name: str):
    """T = page("lo", "report"); T("title", n=3). Values go in as text, so a name with braces is harmless."""
    d = load(lang, name)
    return lambda key, **values: re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), d[key])
