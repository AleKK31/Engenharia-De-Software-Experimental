"""
collect_metrics.py — Coleta métricas mensais para projetos filtrados.

Para cada projeto em output/projects_filtered.csv, e para cada mês
do período first_run_date → last_run_date, coleta:

  - commit_activity      : proporção de dias do mês com ≥ 1 commit  (0–1)
  - build_duration_median: mediana em minutos de runs de CI bem-sucedidos
  - time_to_fix_median   : mediana em horas para recuperar builds quebrados
  - test_coverage        : % de cobertura via Coveralls ou CodeCov (uma vez
                           por projeto, repetida para todos os meses)

Também coleta LOC via CodeTabs e atualiza size_category / loc no
projects_filtered.csv.

Checkpoint: verifica repos já presentes em output/metrics_monthly.csv
            antes de reprocessar.

Uso:
    python collect_metrics.py
"""

import calendar
import csv
import logging
import statistics
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from tqdm import tqdm

from utils import get_github_session, github_get, paginate_github

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

BASE_URL   = "https://api.github.com"
OUTPUT_DIR = Path("output")

FILTERED_FILE = OUTPUT_DIR / "projects_filtered.csv"
METRICS_FILE  = OUTPUT_DIR / "metrics_monthly.csv"

METRICS_COLS = [
    "repo", "category", "year_month",
    "commit_activity", "build_duration_median",
    "time_to_fix_median", "test_coverage",
]

FILTERED_COLS = [
    "repo", "category", "size_category", "loc",
    "default_branch", "first_run_date", "last_run_date",
    "months_of_history", "total_ci_runs", "ci_workflow_ids",
]


def get_loc(owner: str, repo: str) -> tuple[int | None, str]:
    """
    Obtém total de linhas de código via API CodeTabs.

    https://api.codetabs.com/v1/loc?github={owner}/{repo}

    Returns:
        (total_loc, size_category)
        size_category: 'small' ≤ 10 k | 'medium' ≤ 100 k | 'large' > 100 k
        Retorna (None, 'unknown') em caso de falha.
    """
    url = f"https://api.codetabs.com/v1/loc?github={owner}/{repo}"

    for attempt in range(3):
        try:
            resp = requests.get(url, timeout=60)

            if resp.status_code == 429:
                logger.warning("CodeTabs rate limit. Aguardando 60s…")
                time.sleep(60)
                continue

            if resp.status_code != 200:
                logger.debug(f"CodeTabs {resp.status_code} para {owner}/{repo}")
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

            size_cat = (
                "small"  if total <= 10_000 else
                "medium" if total <= 100_000 else
                "large"
            )
            return total, size_cat

        except requests.exceptions.Timeout:
            logger.warning(f"CodeTabs timeout para {owner}/{repo}. Tentativa {attempt + 1}/3")
            time.sleep(2 ** attempt)
        except Exception as exc:
            logger.warning(f"CodeTabs erro para {owner}/{repo}: {exc}")
            break

    return None, "unknown"


def get_test_coverage(owner: str, repo: str) -> float | None:
    """
    Tenta obter % de cobertura de testes (Coveralls primeiro, depois CodeCov).

    Returns:
        Float 0–100 ou None se não disponível em nenhum serviço.
    """
    try:
        resp = requests.get(
            f"https://coveralls.io/github/{owner}/{repo}.json",
            timeout=15,
        )
        if resp.status_code == 200:
            pct = resp.json().get("covered_percent")
            if pct is not None:
                return float(pct)
    except Exception:
        pass

    try:
        resp = requests.get(
            f"https://codecov.io/api/v2/github/{owner}/repos/{repo}/",
            timeout=15,
            headers={"Accept": "application/json"},
        )
        if resp.status_code == 200:
            totals = resp.json().get("totals", {})
            pct = totals.get("coverage")
            if pct is not None:
                return float(pct)
    except Exception:
        pass

    return None


def _get_commits_in_range(
    session, owner: str, repo: str, start: datetime, end: datetime
) -> list[dict]:
    """Retorna lista de commits entre start e end (inclusive)."""
    url = f"{BASE_URL}/repos/{owner}/{repo}/commits"
    params = {
        "since": start.isoformat(),
        "until": end.isoformat(),
    }
    result = paginate_github(session, url, params)
    return result if isinstance(result, list) else []


def compute_commit_activity(
    commits: list[dict], year: int, month: int
) -> float:
    """
    Proporção de dias do mês com ao menos 1 commit (0.0 a 1.0).

    Args:
        commits: lista de commits da API GitHub (cada item tem commit.author.date).
        year, month: mês de referência para calcular total de dias.
    """
    if not commits:
        return 0.0

    days_with_commits: set[int] = set()
    for c in commits:
        date_str = (
            c.get("commit", {})
            .get("author", {})
            .get("date", "")
        )
        if not date_str:
            date_str = (
                c.get("commit", {})
                .get("committer", {})
                .get("date", "")
            )
        if date_str:
            try:
                dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                days_with_commits.add(dt.day)
            except ValueError:
                pass

    total_days = calendar.monthrange(year, month)[1]
    return len(days_with_commits) / total_days


def _get_ci_runs_in_range(
    session,
    owner: str,
    repo: str,
    ci_workflow_ids: list[int],
    start: datetime,
    end: datetime,
) -> list[dict]:
    """
    Retorna todos os runs de CI (de qualquer workflow em ci_workflow_ids)
    dentro do intervalo [start, end], ordenados por created_at crescente.

    Usa o parâmetro `created` da API (formato: 'YYYY-MM-DD..YYYY-MM-DD').
    """
    start_s = start.strftime("%Y-%m-%d")
    end_s   = end.strftime("%Y-%m-%d")
    date_filter = f"{start_s}..{end_s}"

    all_runs: list[dict] = []

    for wf_id in ci_workflow_ids:
        url    = f"{BASE_URL}/repos/{owner}/{repo}/actions/workflows/{wf_id}/runs"
        params = {"created": date_filter}
        runs   = paginate_github(session, url, params, result_key="workflow_runs")
        if isinstance(runs, list):
            all_runs.extend(runs)

    def _dt(run: dict) -> datetime:
        s = run.get("created_at", "")
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return datetime.min.replace(tzinfo=timezone.utc)

    all_runs.sort(key=_dt)
    return all_runs


def compute_build_duration_median(runs: list[dict]) -> float | None:
    """
    Mediana da duração em minutos dos runs de CI com conclusion='success'.

    Duration = updated_at − run_started_at  (fallback: created_at)

    Returns:
        Mediana em minutos, ou None se sem runs de sucesso.
    """
    durations: list[float] = []

    for run in runs:
        if run.get("conclusion") != "success":
            continue

        end_s   = run.get("updated_at", "")
        start_s = run.get("run_started_at") or run.get("created_at", "")

        if not end_s or not start_s:
            continue

        try:
            end_dt   = datetime.fromisoformat(end_s.replace("Z", "+00:00"))
            start_dt = datetime.fromisoformat(start_s.replace("Z", "+00:00"))
            minutes  = (end_dt - start_dt).total_seconds() / 60
            if minutes >= 0:
                durations.append(minutes)
        except ValueError:
            pass

    return statistics.median(durations) if durations else None


def compute_time_to_fix_median(runs: list[dict]) -> float | None:
    """
    Mediana em horas do tempo que builds quebrados levam para ser corrigidos.

    Algoritmo:
      - Itera os runs em ordem cronológica (mais antigo → mais recente).
      - Ao encontrar o INÍCIO de uma sequência de falhas (failure/timed_out),
        registra o timestamp desse primeiro run com falha.
      - Ao encontrar o próximo run com conclusion='success', calcula:
            tempo_quebrado = success.created_at − failure_streak_start.created_at
      - Coleta todos os tempos e retorna a mediana.

    Runs com conclusão cancelada/skipped/etc. são ignorados (não quebram
    nem consertam a streak).

    Returns:
        Mediana em horas, ou None se sem transições falha→sucesso.
    """
    FAIL_CONCLUSIONS    = {"failure", "timed_out", "startup_failure"}
    SUCCESS_CONCLUSIONS = {"success"}
    IGNORE_CONCLUSIONS  = {"cancelled", "skipped", "stale", None}

    fix_times: list[float] = []

    streak_start_dt: datetime | None = None

    for run in runs:
        conclusion = run.get("conclusion")

        if conclusion in IGNORE_CONCLUSIONS:
            continue 

        created_s = run.get("created_at", "")
        try:
            created_dt = datetime.fromisoformat(created_s.replace("Z", "+00:00"))
        except ValueError:
            continue

        if conclusion in FAIL_CONCLUSIONS:
            if streak_start_dt is None:
                streak_start_dt = created_dt

        elif conclusion in SUCCESS_CONCLUSIONS:
            if streak_start_dt is not None:
                hours = (created_dt - streak_start_dt).total_seconds() / 3600
                if hours >= 0:
                    fix_times.append(hours)
                streak_start_dt = None

    return statistics.median(fix_times) if fix_times else None


def generate_months(
    start: datetime, end: datetime
) -> list[tuple[int, int, datetime, datetime]]:
    """
    Gera lista de meses calendário entre start e end.

    Returns:
        Lista de (year, month, month_start_utc, month_end_utc).
    """
    months: list[tuple[int, int, datetime, datetime]] = []
    cur = date(start.year, start.month, 1)
    end_date = date(end.year, end.month, 1)

    while cur <= end_date:
        y, m = cur.year, cur.month
        last_day = calendar.monthrange(y, m)[1]
        month_start = datetime(y, m, 1, 0, 0, 0, tzinfo=timezone.utc)
        month_end   = datetime(y, m, last_day, 23, 59, 59, tzinfo=timezone.utc)
        months.append((y, m, month_start, month_end))

        cur = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)

    return months


def collect_project_metrics(
    session, project: dict
) -> list[dict]:
    """
    Coleta métricas mensais de um projeto filtrado.

    Args:
        session: sessão autenticada.
        project: linha do projects_filtered.csv como dicionário.

    Returns:
        Lista de dicionários com campos METRICS_COLS.
    """
    repo     = project.get("repo", "")
    if not repo or "/" not in repo:
        raise ValueError(f"Campo 'repo' ausente ou inválido no projeto: {dict(project)}")
    owner, repo_name = repo.split("/", 1)
    category = project.get("category", "")

    ci_ids_str = project.get("ci_workflow_ids", "")
    try:
        ci_ids = [int(x.strip()) for x in ci_ids_str.split(",") if x.strip()]
    except ValueError:
        logger.warning(f"{repo}: IDs de workflow inválidos: '{ci_ids_str}'")
        ci_ids = []

    if not ci_ids:
        logger.warning(f"{repo}: sem IDs de CI workflows, pulando coleta de runs.")

    try:
        first_run = datetime.fromisoformat(project["first_run_date"])
        last_run  = datetime.fromisoformat(project["last_run_date"])
    except (ValueError, KeyError) as exc:
        logger.warning(f"{repo}: datas de run inválidas — {exc}")
        return []

    coverage = get_test_coverage(owner, repo_name)

    months = generate_months(first_run, last_run)

    rows: list[dict] = []

    for year, month, m_start, m_end in months:
        year_month = f"{year}-{month:02d}"

        commits = _get_commits_in_range(session, owner, repo_name, m_start, m_end)
        commit_act = compute_commit_activity(commits, year, month)

        if ci_ids:
            ci_runs = _get_ci_runs_in_range(session, owner, repo_name, ci_ids, m_start, m_end)
        else:
            ci_runs = []

        build_dur  = compute_build_duration_median(ci_runs)
        time_to_fix = compute_time_to_fix_median(ci_runs)

        rows.append(
            {
                "repo":                  repo,
                "category":              category,
                "year_month":            year_month,
                "commit_activity":       round(commit_act, 4),
                "build_duration_median": round(build_dur, 2) if build_dur is not None else None,
                "time_to_fix_median":    round(time_to_fix, 2) if time_to_fix is not None else None,
                "test_coverage":         round(coverage, 2) if coverage is not None else None,
            }
        )

    return rows


def _load_processed_repos() -> set[str]:
    """Retorna repos já com métricas salvas (para evitar reprocessar)."""
    if not METRICS_FILE.exists():
        return set()
    processed: set[str] = set()
    with open(METRICS_FILE, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            processed.add(row.get("repo", ""))
    return processed


def _append_metrics(rows: list[dict]) -> None:
    if not rows:
        return
    needs_header = not METRICS_FILE.exists()
    with open(METRICS_FILE, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=METRICS_COLS)
        if needs_header:
            writer.writeheader()
        writer.writerows(rows)


def _read_filtered_csv() -> list[dict]:
    """Lê projects_filtered.csv e retorna lista de dicts."""
    with open(FILTERED_FILE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _update_loc_in_filtered(loc_updates: list[dict]) -> None:
    """
    Atualiza campos loc e size_category em projects_filtered.csv.

    Só salva entradas com repo válido (não vazio) para evitar
    corromper o arquivo quando ocorrem erros anteriores.

    Args:
        loc_updates: lista de {'repo', 'loc', 'size_category'}.
    """
    valid_updates = [u for u in loc_updates if u.get("repo", "").strip()]
    if not valid_updates:
        return

    updates = {u["repo"]: u for u in valid_updates}
    rows    = _read_filtered_csv()

    valid_rows = [r for r in rows if r.get("repo", "").strip()]
    if not valid_rows:
        logger.warning("_update_loc_in_filtered: nenhuma linha válida no CSV. Abortando reescrita.")
        return

    for row in valid_rows:
        upd = updates.get(row.get("repo"))
        if upd:
            row["loc"]           = upd.get("loc", "")
            row["size_category"] = upd.get("size_category", "")

    with open(FILTERED_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FILTERED_COLS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(valid_rows)

    logger.info(f"projects_filtered.csv atualizado com LOC de {len(valid_updates)} projetos.")


def collect_all_metrics() -> None:
    """
    Para cada projeto em projects_filtered.csv:
      1. Coleta LOC via CodeTabs.
      2. Coleta métricas mensais (commits, builds, time-to-fix, coverage).
      3. Salva imediatamente em metrics_monthly.csv.

    Retoma de onde parou se interrompido (checkpoint por repo).
    """
    OUTPUT_DIR.mkdir(exist_ok=True)

    if not FILTERED_FILE.exists():
        raise FileNotFoundError(
            f"'{FILTERED_FILE}' não encontrado. "
            "Execute primeiro: python filter_projects.py"
        )

    projects  = _read_filtered_csv()
    processed = _load_processed_repos()
    logger.info(f"Projetos filtrados: {len(projects)}")
    logger.info(f"Já com métricas:    {len(processed)}")

    valid_projects = [p for p in projects if p.get("repo", "").strip()]
    if len(valid_projects) < len(projects):
        logger.warning(f"{len(projects) - len(valid_projects)} linha(s) sem 'repo' ignoradas no CSV.")

    to_process = [p for p in valid_projects if p.get("repo") not in processed]
    logger.info(f"Restantes:          {len(to_process)}")

    if not to_process:
        logger.info("Nenhum projeto novo para processar.")
        return

    session     = get_github_session()
    loc_updates = []

    with tqdm(total=len(to_process), desc="Coletando métricas", unit="proj") as pbar:
        for project in to_process:
            repo  = project.get("repo", "")
            owner, repo_name = repo.split("/", 1) if "/" in repo else ("", repo)

            pbar.set_description(f"Coletando: {repo}")

            try:
                loc, size_cat = get_loc(owner, repo_name)
                loc_updates.append({"repo": repo, "loc": loc, "size_category": size_cat})

                rows = collect_project_metrics(session, project)
                _append_metrics(rows)

                logger.debug(f"{repo}: {len(rows)} meses coletados | LOC={loc} ({size_cat})")

            except KeyboardInterrupt:
                logger.info("\nInterrompido. Progresso salvo.")
                _update_loc_in_filtered(loc_updates)
                raise
            except Exception as exc:
                logger.error(f"Erro em {repo}: {exc}", exc_info=True)

            pbar.update(1)

    _update_loc_in_filtered(loc_updates)
    logger.info(f"Métricas salvas em: {METRICS_FILE}")


if __name__ == "__main__":
    collect_all_metrics()
