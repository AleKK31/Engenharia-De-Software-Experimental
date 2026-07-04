"""
prepare_input.py — Gera os CSVs de entrada a partir do dataset de Gonzalez et al. (2020).

Lê:   data-MLverse-MSR20/repo-metadata.csv
Gera: input/ml_projects.csv      (Applied + Tool → ML)
      input/nonml_projects.csv   (No AI-ML       → non-ML)

Uso:
    python prepare_input.py
"""

import csv
import logging
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

DATASET_PATH = Path("data-MLverse-MSR20/repo-metadata.csv")
INPUT_DIR = Path("input")

CATEGORY_MAP = {
    "Applied": "ML",
    "Tool": "ML",
    "No AI-ML": "non-ML",
}


def prepare_inputs() -> tuple[int, int]:
    """
    Lê o dataset e particiona em CSVs de entrada para ML e non-ML.

    Returns:
        Tupla (n_ml, n_nonml) com quantidade de projetos em cada arquivo.
    """
    if not DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Dataset não encontrado em '{DATASET_PATH}'. "
            "Verifique se você está executando na raiz do projeto."
        )

    INPUT_DIR.mkdir(exist_ok=True)

    ml_rows = []
    nonml_rows = []
    skipped = 0

    with open(DATASET_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_cat = row.get("Category", "").strip()
            full_name = row.get("full_name", "").strip()

            if not full_name or "/" not in full_name:
                skipped += 1
                continue

            label = CATEGORY_MAP.get(raw_cat)
            if label is None:
                skipped += 1
                continue

            entry = {"repo_name": full_name, "category": label}
            if label == "ML":
                ml_rows.append(entry)
            else:
                nonml_rows.append(entry)

    ml_path = INPUT_DIR / "ml_projects.csv"
    _write_csv(ml_path, ["repo_name", "category"], ml_rows)
    logger.info(f"ML       → {len(ml_rows):5d} projetos  ▸  {ml_path}")

    nonml_path = INPUT_DIR / "nonml_projects.csv"
    _write_csv(nonml_path, ["repo_name", "category"], nonml_rows)
    logger.info(f"non-ML   → {len(nonml_rows):5d} projetos  ▸  {nonml_path}")

    if skipped:
        logger.warning(f"Registros ignorados (sem full_name ou categoria inválida): {skipped}")

    return len(ml_rows), len(nonml_rows)


def _write_csv(path: Path, fieldnames: list, rows: list) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    n_ml, n_nonml = prepare_inputs()
    logger.info(f"Total: {n_ml + n_nonml} projetos gerados.")
