"""
balance_projects.py — Busca complementar de projetos non-ML para balancear o dataset.

Estratégia:
  1. Lê projects_filtered.csv para saber a contagem atual (184 ML, 85 non-ML).
  2. Busca repos populares no GitHub via Search API (ordenados por estrelas).
  3. Descarta repos ML-relacionados via tópicos e descrição.
  4. Aplica os mesmos 5 critérios de filter_projects.py.
  5. Adiciona aprovados ao projects_filtered.csv como non-ML.
  6. Para quando non-ML count == ML count.

Checkpoint: output/balance_checkpoint.csv (retoma de onde parou)

Uso:
    python balance_projects.py
    python main.py --step balance
"""

import csv
import logging
from pathlib import Path

from tqdm import tqdm

from utils import get_github_session, github_get
from filter_projects import (
    filter_project,
    OUTPUT_FILE,
    CHECKPOINT_FILE,
    OUTPUT_COLS,
    CHECKPOINT_COLS,
)

logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("output")
BALANCE_CHECKPOINT = OUTPUT_DIR / "balance_checkpoint.csv"
BALANCE_COLS = ["repo", "status", "reason"]

ML_TOPICS = {
    "machine-learning", "deep-learning", "neural-network", "neural-networks",
    "artificial-intelligence", "ai", "nlp", "natural-language-processing",
    "computer-vision", "reinforcement-learning", "tensorflow", "pytorch",
    "keras", "scikit-learn", "ml", "data-science", "llm",
    "large-language-model", "generative-ai", "transformers", "bert", "gpt",
    "image-classification", "object-detection", "stable-diffusion", "chatbot",
    "text-classification", "sentiment-analysis", "image-segmentation",
    "speech-recognition", "recommendation-system", "anomaly-detection",
    "time-series", "feature-engineering", "model-training", "huggingface",
    "openai", "langchain", "rag", "embeddings", "diffusion-models",
}

ML_DESC_KEYWORDS = [
    "machine learning", "deep learning", "neural network", "artificial intelligence",
    "language model", "large language model", "llm", "computer vision",
    "reinforcement learning", "natural language processing", "data science",
    "generative ai", "foundation model", "transformer model",
]


def _is_ml_repo(item: dict) -> bool:
    topics = set(item.get("topics") or [])
    if topics & ML_TOPICS:
        return True
    desc = (item.get("description") or "").lower()
    return any(kw in desc for kw in ML_DESC_KEYWORDS)


def _get_current_state() -> tuple[int, int, set[str]]:
    """Retorna (ml_count, nonml_count, conjunto de repos já aprovados)."""
    if not OUTPUT_FILE.exists():
        return 0, 0, set()
    ml_n = nonml_n = 0
    existing: set[str] = set()
    with open(OUTPUT_FILE, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            repo = row.get("repo", "").strip()
            if not repo:
                continue
            existing.add(repo)
            if row.get("category") == "ML":
                ml_n += 1
            else:
                nonml_n += 1
    return ml_n, nonml_n, existing


def _load_balance_checkpoint() -> set[str]:
    if not BALANCE_CHECKPOINT.exists():
        return set()
    with open(BALANCE_CHECKPOINT, newline="", encoding="utf-8") as f:
        return {row.get("repo", "") for row in csv.DictReader(f) if row.get("repo")}


def _append_balance_ckpt(repo: str, status: str, reason: str = "") -> None:
    needs_header = not BALANCE_CHECKPOINT.exists()
    with open(BALANCE_CHECKPOINT, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=BALANCE_COLS)
        if needs_header:
            w.writeheader()
        w.writerow({"repo": repo, "status": status, "reason": reason})


def _append_filter_ckpt(repo: str, status: str, reason: str = "") -> None:
    needs_header = not CHECKPOINT_FILE.exists()
    with open(CHECKPOINT_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CHECKPOINT_COLS)
        if needs_header:
            w.writeheader()
        w.writerow({"repo": repo, "category": "non-ML", "status": status, "reason": reason})


def _append_output(row: dict) -> None:
    needs_header = not OUTPUT_FILE.exists()
    with open(OUTPUT_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUTPUT_COLS, extrasaction="ignore")
        if needs_header:
            w.writeheader()
        w.writerow(row)


def _search_page(session, q: str, page: int) -> list[dict]:
    resp = github_get(session, "https://api.github.com/search/repositories", {
        "q": q,
        "sort": "stars",
        "order": "desc",
        "per_page": 100,
        "page": page,
    })
    if resp is None:
        return []
    return resp.json().get("items", [])


def balance_nonml_projects(target_count: int | None = None) -> None:
    """
    Adiciona projetos non-ML ao dataset até atingir target_count.

    Args:
        target_count: número alvo de projetos non-ML (padrão: igual ao ML count).
    """
    OUTPUT_DIR.mkdir(exist_ok=True)

    ml_count, nonml_count, existing_repos = _get_current_state()

    if target_count is None:
        target_count = ml_count

    logger.info(f"ML: {ml_count} | non-ML: {nonml_count} | Alvo non-ML: {target_count}")

    needed = target_count - nonml_count
    if needed <= 0:
        logger.info("Dataset já balanceado.")
        return

    logger.info(f"Precisamos de {needed} projetos non-ML adicionais.")

    # Repos já vistos (aprovados + reprovados no filtro original + balance checkpoint)
    already_filtered: set[str] = set()
    if CHECKPOINT_FILE.exists():
        with open(CHECKPOINT_FILE, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                r = row.get("repo", "").strip()
                if r:
                    already_filtered.add(r)

    balance_checked = _load_balance_checkpoint()
    skip: set[str] = existing_repos | already_filtered | balance_checked

    session = get_github_session()

    # Faixas de estrelas: do mais popular ao menos popular
    # Cada faixa retorna até 1000 resultados via Search API
    # Nota: a query usa espaço como separador (não +); requests codifica espaço
    # como + na URL, que o GitHub interpreta corretamente como separador.
    star_ranges = [
        ("stars:>10000",       "≥10k ★"),
        ("stars:5000..10000",  "5k-10k ★"),
        ("stars:2000..4999",   "2k-5k ★"),
        ("stars:1000..1999",   "1k-2k ★"),
        ("stars:500..999",     "500-1k ★"),
        ("stars:200..499",     "200-500 ★"),
        ("stars:100..199",     "100-200 ★"),
    ]

    found = 0

    with tqdm(total=needed, desc="Balanceando non-ML", unit="proj") as pbar:
        for star_filter, label in star_ranges:
            if found >= needed:
                break

            q = f"{star_filter} pushed:>=2023-01-01"
            logger.info(f"Buscando {label} ({q})…")

            for page in range(1, 11):   # máx 10 páginas = 1 000 resultados
                if found >= needed:
                    break

                items = _search_page(session, q, page)
                if not items:
                    break

                for item in items:
                    if found >= needed:
                        break

                    full_name = item.get("full_name", "")
                    if not full_name or full_name in skip:
                        continue

                    skip.add(full_name)

                    if _is_ml_repo(item):
                        _append_balance_ckpt(full_name, "skipped_ml")
                        continue

                    pbar.set_postfix_str(full_name)

                    try:
                        passed, reason, data = filter_project(session, full_name, "non-ML")

                        if passed:
                            _append_output(data)
                            _append_filter_ckpt(full_name, "passed")
                            _append_balance_ckpt(full_name, "passed")
                            found += 1
                            pbar.update(1)
                            logger.info(
                                f"[{nonml_count + found}/{target_count}] {full_name} ✓"
                            )
                        else:
                            _append_filter_ckpt(full_name, "failed", reason)
                            _append_balance_ckpt(full_name, "failed", reason)

                    except KeyboardInterrupt:
                        logger.info(f"\nInterrompido. {found} projetos adicionados.")
                        raise
                    except Exception as exc:
                        logger.error(f"Erro em {full_name}: {exc}", exc_info=True)
                        _append_balance_ckpt(full_name, "error", str(exc))

    final_ml, final_nonml, _ = _get_current_state()
    logger.info(
        f"\nBalanceamento concluído → ML: {final_ml} | non-ML: {final_nonml} "
        f"(adicionados: {found})"
    )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    balance_nonml_projects()
