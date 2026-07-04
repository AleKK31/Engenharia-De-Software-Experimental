"""
main.py — Orquestrador do pipeline de coleta de dados.

Etapas:
  1. prepare  → Gera input/ml_projects.csv e input/nonml_projects.csv
  2. filter   → Filtra projetos e gera output/projects_filtered.csv
  2b. balance → Busca non-ML adicionais para balancear o dataset
  3. collect  → Coleta métricas mensais → output/metrics_monthly.csv

Uso:
    python main.py                           # Executa prepare+filter+collect
    python main.py --step prepare            # Apenas etapa 1
    python main.py --step filter             # Apenas etapa 2
    python main.py --step balance            # Apenas etapa 2b
    python main.py --step collect            # Apenas etapa 3
    python main.py --step balance collect    # Etapas 2b e 3
    python main.py --log DEBUG               # Log verboso
"""

import argparse
import logging
import sys
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def step_prepare() -> None:
    from prepare_input import prepare_inputs
    logger.info("══ ETAPA 1: Preparando arquivos de entrada ══")
    n_ml, n_nonml = prepare_inputs()
    logger.info(f"   ML={n_ml} | non-ML={n_nonml} projetos gerados.")


def step_filter() -> None:
    from filter_projects import filter_all_projects
    logger.info("══ ETAPA 2: Filtrando projetos ══")
    filter_all_projects()


def step_collect() -> None:
    from collect_metrics import collect_all_metrics
    logger.info("══ ETAPA 3: Coletando métricas mensais ══")
    collect_all_metrics()


def step_balance(target: int | None = None) -> None:
    from balance_projects import balance_nonml_projects
    logger.info("══ ETAPA 2b: Balanceando projetos non-ML ══")
    balance_nonml_projects(target_count=target)

STEP_MAP = {
    "prepare": step_prepare,
    "filter":  step_filter,
    "balance": step_balance,
    "collect": step_collect,
}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pipeline de coleta de dados empíricos de CI em projetos ML/non-ML.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--step",
        nargs="+",
        choices=["prepare", "filter", "balance", "collect", "all"],
        default=["all"],
        metavar="STEP",
        help="Etapas a executar (prepare | filter | balance | collect | all). Padrão: all.",
    )
    parser.add_argument(
        "--log",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
        help="Nível de log. Padrão: INFO.",
    )

    args = parser.parse_args()

    logging.getLogger().setLevel(getattr(logging, args.log))

    steps = args.step
    if "all" in steps:
        steps = ["prepare", "filter", "collect"]

    t0 = time.time()

    try:
        for step in steps:
            STEP_MAP[step]()

        elapsed = time.time() - t0
        logger.info(f"\nPipeline concluído em {elapsed / 60:.1f} min.")

    except KeyboardInterrupt:
        logger.info("\nInterrompido pelo usuário. Execute novamente para retomar.")
        sys.exit(0)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        sys.exit(1)
    except Exception as exc:
        logger.error(f"Erro fatal: {exc}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
