"""
fix_unknown_loc.py — Preenche size_category/loc para projetos com valor 'unknown'.

Estratégia:
  1. Retry CodeTabs API (com espera entre chamadas para evitar rate limit).
  2. Fallback: GitHub Languages API → total bytes / 35 ≈ LOC estimado.
     (GitHub Languages conta apenas código-fonte, não histórico git)

Uso:
    python fix_unknown_loc.py
"""

import csv
import logging
import time
from pathlib import Path

import requests

from utils import get_github_session, github_get

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

FILTERED_FILE = Path("output/projects_filtered.csv")
FILTERED_COLS = [
    "repo", "category", "size_category", "loc",
    "default_branch", "first_run_date", "last_run_date",
    "months_of_history", "total_ci_runs", "ci_workflow_ids",
]

CHARS_PER_LINE = 35  


def size_category(loc: int) -> str:
    if loc <= 10_000:
        return "small"
    if loc <= 100_000:
        return "medium"
    return "large"


def get_loc_codetabs(owner: str, repo: str) -> tuple[int | None, str]:
    url = f"https://api.codetabs.com/v1/loc?github={owner}/{repo}"
    for attempt in range(3):
        try:
            resp = requests.get(url, timeout=90)
            if resp.status_code == 429:
                logger.warning("CodeTabs rate limit. Aguardando 90s…")
                time.sleep(90)
                continue
            if resp.status_code != 200:
                return None, "unknown"
            data = resp.json()
            if not isinstance(data, list):
                return None, "unknown"
            total = sum(
                item.get("linesOfCode", 0)
                for item in data
                if isinstance(item, dict)
                and item.get("language", "").strip().lower() != "total"
            )
            if total <= 0:
                return None, "unknown"
            return total, size_category(total)
        except requests.exceptions.Timeout:
            logger.warning(f"CodeTabs timeout ({owner}/{repo}). Tentativa {attempt+1}/3")
            time.sleep(5 * (attempt + 1))
        except Exception as exc:
            logger.warning(f"CodeTabs erro ({owner}/{repo}): {exc}")
            break
    return None, "unknown"


def get_loc_github_languages(session, owner: str, repo: str) -> tuple[int | None, str]:
    """
    Obtém LOC estimado via GitHub Languages API.

    GitHub retorna bytes por linguagem (apenas código-fonte, não histórico).
    Estimativa: total_bytes / CHARS_PER_LINE ≈ LOC.
    """
    resp = github_get(session, f"https://api.github.com/repos/{owner}/{repo}/languages")
    if resp is None:
        return None, "unknown"
    lang_bytes = resp.json()
    total_bytes = sum(lang_bytes.values())
    if total_bytes <= 0:
        return None, "unknown"
    estimated_loc = total_bytes // CHARS_PER_LINE
    return estimated_loc, size_category(estimated_loc)


def fix_unknown_loc() -> None:
    if not FILTERED_FILE.exists():
        logger.error(f"Arquivo não encontrado: {FILTERED_FILE}")
        return

    with open(FILTERED_FILE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    unknowns = [r for r in rows if r.get("size_category", "").strip() in ("", "unknown")]
    logger.info(f"Projetos com size_category unknown: {len(unknowns)}")

    if not unknowns:
        logger.info("Nenhum unknown encontrado. Nada a fazer.")
        return

    session = get_github_session()
    updated = 0

    for i, row in enumerate(rows):
        if row.get("size_category", "").strip() not in ("", "unknown"):
            continue

        repo_full = row.get("repo", "").strip()
        if not repo_full or "/" not in repo_full:
            continue

        owner, repo = repo_full.split("/", 1)
        logger.info(f"[{updated+1}/{len(unknowns)}] {repo_full}…")

        time.sleep(2)
        loc, sz = get_loc_codetabs(owner, repo)

        if sz == "unknown":
            logger.info(f"  CodeTabs falhou → fallback GitHub Languages")
            loc, sz = get_loc_github_languages(session, owner, repo)

        if sz != "unknown":
            rows[i]["size_category"] = sz
            rows[i]["loc"] = str(loc) if loc else ""
            logger.info(f"  ✓ {sz} ({loc:,} LOC)")
            updated += 1
        else:
            logger.warning(f"  ✗ Não foi possível obter LOC para {repo_full}")

    with open(FILTERED_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FILTERED_COLS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(r for r in rows if r.get("repo", "").strip())

    logger.info(f"\nConcluído: {updated} projetos atualizados de {len(unknowns)} unknowns.")


if __name__ == "__main__":
    fix_unknown_loc()
