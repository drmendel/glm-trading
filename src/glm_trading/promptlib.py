"""Prompt templates (versioned files) and the freeze lock that guards the Test Period."""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from pathlib import Path
from string import Template

NAMES = ("evidence_system", "evidence_user", "fundamental_system", "fundamental_user")


def load(name: str) -> str:
    return resources.files("glm_trading").joinpath("prompts", f"{name}.md").read_text()


def render(name: str, **values) -> str:
    return Template(load(name)).substitute(**values)


def company_vars(cfg) -> dict[str, str]:
    return {"company": cfg.company, "exchange": cfg.exchange, "ticker": cfg.ticker}


def fingerprint() -> dict[str, str]:
    return {n: hashlib.sha256(load(n).encode()).hexdigest() for n in NAMES}


def write_lock(path: Path) -> dict[str, str]:
    fp = fingerprint()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fp, indent=2) + "\n")
    return fp


class PromptsChangedError(RuntimeError):
    pass


def check_lock(path: Path) -> None:
    """The Test Period may only run with the prompts frozen after the Design Period."""
    if not path.exists():
        raise PromptsChangedError(f"{path} missing: run `glm-trading freeze` after the Design Period")
    locked = json.loads(path.read_text())
    changed = [n for n, h in fingerprint().items() if locked.get(n) != h]
    if changed:
        raise PromptsChangedError(f"prompts changed since freeze: {', '.join(changed)}")
