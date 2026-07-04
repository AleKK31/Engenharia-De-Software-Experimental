"""
filter_projects.py — Filtra projetos GitHub para o estudo empírico de CI.

Critérios (aplicados nessa ordem):
  1. pushed_at entre 2023-01-01 e 2025-12-31
  2. Pelo menos 1 arquivo YAML em .github/workflows/
  3. Pelo menos 1 workflow classificado como CI:
       - trigger: push ou pull_request
       - nome de job/step contém: test, build, ci, continuous integration
  4. Pelo menos 100 runs de CI no total
  5. Pelo menos 6 meses de histórico de runs (last_run - first_run ≥ 180 dias)

Checkpoint: output/filter_checkpoint.csv (retoma de onde parou)
Saída:      output/projects_filtered.csv

Uso:
    python filter_projects.py
"""

import base64
import csv
import logging
from datetime import datetime, timezone
from pathlib import Path

import yaml
from tqdm import tqdm

from utils import get_github_session, github_get, paginate_github

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

BASE_URL = "https://api.github.com"

PUSHED_AT_START  = datetime(2023, 1, 1, tzinfo=timezone.utc)
PUSHED_AT_END    = None          
MIN_CI_RUNS      = 100
MIN_HISTORY_DAYS = 180           

CI_KEYWORDS  = {"test", "tests", "testing", "build", "builds", "ci", "continuous integration"}
CI_TRIGGERS  = {"push", "pull_request"}

INPUT_DIR       = Path("input")
OUTPUT_DIR      = Path("output")
CHECKPOINT_FILE = OUTPUT_DIR / "filter_checkpoint.csv"
OUTPUT_FILE     = OUTPUT_DIR / "projects_filtered.csv"

OUTPUT_COLS     = [
    "repo", "category", "size_category", "loc",
    "default_branch", "first_run_date", "last_run_date",
    "months_of_history", "total_ci_runs", "ci_workflow_ids",
]
CHECKPOINT_COLS = ["repo", "category", "status", "reason"]


def _parse_dt(s: str) -> datetime | None:
    """Converte string ISO 8601 para datetime ciente de UTC."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def get_repo_meta(session, repo: str) -> dict | None:
    """Retorna os metadados do repositório ou None se inacessível."""
    resp = github_get(session, f"{BASE_URL}/repos/{repo}")
    return resp.json() if resp else None


def get_workflow_files(session, repo: str) -> list[dict]:
    """
    Lista arquivos .yml/.yaml em .github/workflows/.

    Returns:
        Lista de dicts com 'name', 'path', 'sha' (estrutura da API Contents).
    """
    resp = github_get(session, f"{BASE_URL}/repos/{repo}/contents/.github/workflows")
    if resp is None:
        return []
    data = resp.json()
    if not isinstance(data, list):
        return []
    return [
        f for f in data
        if isinstance(f, dict)
        and f.get("type") == "file"
        and f.get("name", "").lower().endswith((".yml", ".yaml"))
    ]

def _has_ci_trigger(on_field) -> bool:
    """
    Verifica se o campo 'on' do YAML contém push ou pull_request.

    Suporta:
      on: push
      on: [push, pull_request]
      on:
        push: ...
        pull_request: ...
    """
    if on_field is None:
        return False
    if isinstance(on_field, str):
        return on_field in CI_TRIGGERS
    if isinstance(on_field, list):
        return any(t in CI_TRIGGERS for t in on_field)
    if isinstance(on_field, dict):
        return any(t in CI_TRIGGERS for t in on_field)
    return False


def _has_ci_keyword_in_jobs(jobs: dict) -> bool:
    """
    Verifica se nome de algum job ou step contém palavra-chave de CI.

    Args:
        jobs: dicionário {job_id: job_def} do YAML.
    """
    if not isinstance(jobs, dict):
        return False

    for job_id, job_def in jobs.items():
        if any(kw in str(job_id).lower() for kw in CI_KEYWORDS):
            return True

        if not isinstance(job_def, dict):
            continue

        job_name = str(job_def.get("name", "")).lower()
        if any(kw in job_name for kw in CI_KEYWORDS):
            return True

        for step in job_def.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            step_name = str(step.get("name", "")).lower()
            if any(kw in step_name for kw in CI_KEYWORDS):
                return True

    return False


def is_ci_workflow(yaml_content: str) -> bool:
    """
    Retorna True se o workflow é de CI:
      - tem trigger push ou pull_request
      - tem palavra-chave de CI em algum job/step
    """
    try:
        parsed = yaml.safe_load(yaml_content)
    except yaml.YAMLError:
        return False

    if not isinstance(parsed, dict):
        return False

    on_field = parsed.get("on") if "on" in parsed else parsed.get(True)
    if not _has_ci_trigger(on_field):
        return False

    return _has_ci_keyword_in_jobs(parsed.get("jobs", {}))


def _download_file_content(session, repo: str, path: str) -> str | None:
    """Baixa e decodifica (base64) o conteúdo de um arquivo via API Contents."""
    resp = github_get(session, f"{BASE_URL}/repos/{repo}/contents/{path}")
    if resp is None:
        return None
    data = resp.json()
    encoded = data.get("content", "")
    if not encoded:
        return None
    try:
        return base64.b64decode(encoded).decode("utf-8", errors="replace")
    except Exception:
        return None


def get_ci_workflow_ids(session, repo: str, workflow_files: list[dict]) -> list[int]:
    """
    Retorna IDs (GitHub Actions) dos workflows classificados como CI.

    Processo:
      1. Baixa os metadados dos workflows registrados no repositório.
      2. Para cada arquivo YAML em .github/workflows/, baixa o conteúdo
         e verifica se é CI.
      3. Faz o mapeamento path → ID.

    Args:
        session:        sessão autenticada.
        repo:           owner/repo.
        workflow_files: saída de get_workflow_files().

    Returns:
        Lista de IDs inteiros dos workflows de CI.
    """
    if not workflow_files:
        return []

    resp = github_get(session, f"{BASE_URL}/repos/{repo}/actions/workflows")
    if resp is None:
        return []

    registered: dict[str, int] = {
        wf["path"]: wf["id"]
        for wf in resp.json().get("workflows", [])
        if wf.get("state") == "active"
    }

    ci_ids: list[int] = []

    for wf_file in workflow_files:
        file_path = wf_file.get("path", "")
        content = _download_file_content(session, repo, file_path)
        if content is None:
            continue

        if not is_ci_workflow(content):
            continue

        wf_id = registered.get(file_path)
        if wf_id:
            ci_ids.append(wf_id)
        else:
            # Fallback: match pelo nome do arquivo
            filename = file_path.rsplit("/", 1)[-1]
            for reg_path, reg_id in registered.items():
                if reg_path.endswith(f"/{filename}"):
                    ci_ids.append(reg_id)
                    break

    return ci_ids

def get_ci_run_stats(
    session, repo: str, ci_workflow_ids: list[int]
) -> tuple[int, datetime | None, datetime | None]:
    """
    Retorna (total_runs, first_run_date, last_run_date) somando todos os
    workflows de CI.

    Usa apenas 2 requisições por workflow (primeira e última página),
    evitando paginar todos os runs.

    Returns:
        Tupla (total_runs, first_run_date, last_run_date).
        Datas são datetimes com UTC; None se sem runs.
    """
    total_runs = 0
    first_dates: list[datetime] = []
    last_dates:  list[datetime] = []

    for wf_id in ci_workflow_ids:
        url = f"{BASE_URL}/repos/{repo}/actions/workflows/{wf_id}/runs"

        resp = github_get(session, url, {"per_page": 1})
        if resp is None:
            continue

        data = resp.json()
        count = data.get("total_count", 0)
        total_runs += count

        if count == 0:
            continue

        runs = data.get("workflow_runs", [])
        if runs:
            dt = _parse_dt(runs[0].get("created_at"))
            if dt:
                last_dates.append(dt)

        if count == 1:
            if last_dates:
                first_dates.append(last_dates[-1])
        else:
            last_page = min((count - 1) // 100 + 1, 200)
            resp_last = github_get(session, url, {"per_page": 100, "page": last_page})
            if resp_last:
                last_page_runs = resp_last.json().get("workflow_runs", [])
                if last_page_runs:
                    dt = _parse_dt(last_page_runs[-1].get("created_at"))
                    if dt:
                        first_dates.append(dt)

    first_run = min(first_dates) if first_dates else None
    last_run  = max(last_dates)  if last_dates  else None

    return total_runs, first_run, last_run

def filter_project(
    session, repo: str, category: str
) -> tuple[bool, str, dict | None]:
    """
    Aplica todos os critérios de filtragem a um projeto.

    Args:
        session:  sessão autenticada.
        repo:     owner/repo.
        category: 'ML' ou 'non-ML'.

    Returns:
        (passed, reason, project_data)
        - passed: True se passou em todos os critérios.
        - reason: motivo da rejeição (vazio se passou).
        - project_data: dicionário com campos de OUTPUT_COLS, ou None.
    """
    meta = get_repo_meta(session, repo)
    if meta is None:
        return False, "repo_inacessivel", None

    if meta.get("archived"):
        return False, "repo_arquivado", None

    pushed_at = _parse_dt(meta.get("pushed_at"))
    if pushed_at is None:
        return False, "sem_pushed_at", None

    if pushed_at < PUSHED_AT_START:
        return False, f"pushed_at_antes_de_2023 ({meta.get('pushed_at')})", None

    default_branch = meta.get("default_branch", "main")

    wf_files = get_workflow_files(session, repo)
    if not wf_files:
        return False, "sem_workflow_yaml", None

    ci_ids = get_ci_workflow_ids(session, repo, wf_files)
    if not ci_ids:
        return False, "sem_workflow_ci", None

    total_runs, first_run, last_run = get_ci_run_stats(session, repo, ci_ids)

    if total_runs < MIN_CI_RUNS:
        return False, f"poucos_runs_ci ({total_runs})", None

    if first_run is None or last_run is None:
        return False, "sem_datas_de_run", None

    history_days   = (last_run - first_run).days
    history_months = history_days / 30.0

    if history_days < MIN_HISTORY_DAYS:
        return False, f"historico_insuficiente ({history_months:.1f} meses)", None

    project_data = {
        "repo":             repo,
        "category":         category,
        "size_category":    "",  
        "loc":              "",
        "default_branch":   default_branch,
        "first_run_date":   first_run.isoformat(),
        "last_run_date":    last_run.isoformat(),
        "months_of_history": round(history_months, 1),
        "total_ci_runs":    total_runs,
        "ci_workflow_ids":  ",".join(str(i) for i in ci_ids),
    }

    return True, "", project_data

def _load_checkpoint() -> set[str]:
    """Retorna conjunto de repos já processados (checkpoint)."""
    if not CHECKPOINT_FILE.exists():
        return set()
    with open(CHECKPOINT_FILE, newline="", encoding="utf-8") as f:
        return {row["repo"] for row in csv.DictReader(f)}


def _append_checkpoint(repo: str, category: str, status: str, reason: str = "") -> None:
    needs_header = not CHECKPOINT_FILE.exists()
    with open(CHECKPOINT_FILE, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CHECKPOINT_COLS)
        if needs_header:
            writer.writeheader()
        writer.writerow({"repo": repo, "category": category, "status": status, "reason": reason})


def _append_output(row: dict) -> None:
    needs_header = not OUTPUT_FILE.exists()
    with open(OUTPUT_FILE, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLS)
        if needs_header:
            writer.writeheader()
        writer.writerow(row)

def filter_all_projects() -> None:
    """
    Lê input/ml_projects.csv e input/nonml_projects.csv, aplica os filtros
    e salva os aprovados em output/projects_filtered.csv.

    Usa output/filter_checkpoint.csv para retomar de onde parou.
    """
    OUTPUT_DIR.mkdir(exist_ok=True)

    import pandas as pd  

    all_dfs = []
    for fname, cat in [("ml_projects.csv", "ML"), ("nonml_projects.csv", "non-ML")]:
        fpath = INPUT_DIR / fname
        if not fpath.exists():
            logger.warning(f"Arquivo não encontrado: {fpath}")
            continue
        df = pd.read_csv(fpath)
        df["category"] = cat
        all_dfs.append(df)
        logger.info(f"Carregados {len(df)} projetos {cat} de {fpath}")

    if not all_dfs:
        raise FileNotFoundError(
            "Nenhum CSV de entrada encontrado em input/. "
            "Execute primeiro: python prepare_input.py"
        )

    projects = pd.concat(all_dfs, ignore_index=True)
    logger.info(f"Total a processar: {len(projects)}")

    already_done = _load_checkpoint()
    logger.info(f"Já processados (checkpoint): {len(already_done)}")

    to_process = projects[~projects["repo_name"].isin(already_done)]
    logger.info(f"Restantes: {len(to_process)}")

    if to_process.empty:
        logger.info("Todos os projetos já foram processados.")
        return

    session = get_github_session()

    passed_n = 0
    failed_n = 0

    with tqdm(total=len(to_process), desc="Filtrando", unit="proj") as pbar:
        for _, row in to_process.iterrows():
            repo     = str(row["repo_name"])
            category = str(row["category"])

            pbar.set_postfix_str(repo)

            try:
                passed, reason, data = filter_project(session, repo, category)

                if passed:
                    _append_output(data)
                    _append_checkpoint(repo, category, "passed")
                    passed_n += 1
                else:
                    _append_checkpoint(repo, category, "failed", reason)
                    failed_n += 1

            except KeyboardInterrupt:
                logger.info("\nInterrompido. Progresso salvo no checkpoint.")
                raise
            except Exception as exc:
                logger.error(f"Erro em {repo}: {exc}", exc_info=True)
                _append_checkpoint(repo, category, "error", str(exc))

            pbar.update(1)
            pbar.set_postfix({"✓": passed_n, "✗": failed_n})

    logger.info(f"\nFiltro concluído → aprovados: {passed_n} | reprovados: {failed_n}")
    logger.info(f"Saída: {OUTPUT_FILE}")


if __name__ == "__main__":
    filter_all_projects()
