"""
utils.py — Utilitários compartilhados.

Fornece:
- Sessão autenticada com a API do GitHub
- Controle de rate limit (primário e secundário)
- Paginação genérica de endpoints do GitHub
"""

import os
import time
import logging
import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def get_github_session() -> requests.Session:
    """
    Cria uma sessão HTTP autenticada com a API do GitHub.

    O token é lido da variável de ambiente GITHUB_TOKEN (arquivo .env).

    Returns:
        requests.Session configurada com headers de autenticação.

    Raises:
        EnvironmentError: se GITHUB_TOKEN não estiver definido.
    """
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise EnvironmentError(
            "Variável GITHUB_TOKEN não encontrada. "
            "Crie um arquivo .env com: GITHUB_TOKEN=seu_token"
        )

    session = requests.Session()
    session.headers.update(
        {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
    )
    return session

def github_get(
    session: requests.Session,
    url: str,
    params: dict = None,
    max_retries: int = 5,
) -> requests.Response | None:
    """
    Realiza um GET à API do GitHub com tratamento robusto de rate limit.

    Comportamento:
    - Rate limit primário (X-RateLimit-Remaining == 0): aguarda até X-RateLimit-Reset.
    - Rate limit secundário (403 com mensagem relevante ou 429): aguarda Retry-After.
    - Timeout / ConnectionError: retry com back-off exponencial.
    - 404 / 422 / 451: retorna None sem exceção.

    Args:
        session:     sessão autenticada.
        url:         URL completa do endpoint.
        params:      dicionário de query-string (opcional).
        max_retries: tentativas máximas antes de desistir.

    Returns:
        requests.Response em caso de sucesso, None caso contrário.
    """
    for attempt in range(max_retries):
        try:
            resp = session.get(url, params=params, timeout=30)

            remaining = int(resp.headers.get("X-RateLimit-Remaining", 1))

            if remaining == 0 and resp.status_code in (403, 429):
                reset_ts = int(resp.headers.get("X-RateLimit-Reset", time.time() + 60))
                wait_s = max(reset_ts - time.time(), 0) + 5
                logger.warning(
                    f"Rate limit primário atingido. Aguardando {wait_s:.0f}s "
                    f"(reset às {time.strftime('%H:%M:%S', time.localtime(reset_ts))})…"
                )
                time.sleep(wait_s)
                continue

            if resp.status_code == 401:
                wait_s = 30
                logger.warning(f"401 Unauthorized em {url}. Possível reset de rate limit. Aguardando {wait_s}s…")
                time.sleep(wait_s)
                continue

            if resp.status_code == 403:
                try:
                    msg = resp.json().get("message", "").lower()
                except Exception:
                    msg = ""
                if "rate limit" in msg or "secondary" in msg or "abuse" in msg:
                    wait_s = int(resp.headers.get("Retry-After", 60))
                    logger.warning(f"Rate limit secundário (403). Aguardando {wait_s}s…")
                    time.sleep(wait_s)
                    continue
                logger.debug(f"403 Forbidden: {url}")
                return None

            if resp.status_code == 429:
                wait_s = int(resp.headers.get("Retry-After", 60))
                logger.warning(f"429 Too Many Requests. Aguardando {wait_s}s…")
                time.sleep(wait_s)
                continue

            if resp.status_code in (404, 409, 422, 451):
                logger.debug(f"HTTP {resp.status_code}: {url}")
                return None

            if remaining < 50:
                reset_ts = int(resp.headers.get("X-RateLimit-Reset", time.time() + 60))
                wait_s = max(reset_ts - time.time(), 0) + 10
                logger.warning(
                    f"Rate limit baixo ({remaining} restantes). "
                    f"Aguardando {wait_s:.0f}s…"
                )
                time.sleep(wait_s)

            resp.raise_for_status()
            return resp

        except requests.exceptions.Timeout:
            wait_s = 2 ** attempt
            logger.warning(f"Timeout em {url}. Tentativa {attempt + 1}/{max_retries}. Aguardando {wait_s}s…")
            time.sleep(wait_s)

        except (requests.exceptions.ConnectionError, requests.exceptions.ChunkedEncodingError):
            wait_s = 2 ** attempt
            logger.warning(f"Erro de conexão/stream em {url}. Tentativa {attempt + 1}/{max_retries}. Aguardando {wait_s}s…")
            time.sleep(wait_s)

        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if status >= 500:
                wait_s = 2 ** attempt
                logger.warning(f"HTTP {status} em {url}. Tentativa {attempt + 1}/{max_retries}. Aguardando {wait_s}s…")
                time.sleep(wait_s)
            else:
                logger.error(f"HTTPError {status} em {url}: {exc}")
                return None

    logger.error(f"Falha após {max_retries} tentativas: {url}")
    return None

def paginate_github(
    session: requests.Session,
    url: str,
    params: dict = None,
    result_key: str = None,
    max_pages: int = None,
) -> list:
    """
    Itera por todas as páginas de um endpoint paginado do GitHub.

    Args:
        session:    sessão autenticada.
        url:        endpoint a paginar.
        params:     parâmetros base (per_page é sobrescrito para 100).
        result_key: chave do JSON que contém os itens (ex: 'workflow_runs').
                    Se None e a resposta for lista, usa a lista diretamente.
        max_pages:  limite máximo de páginas (None = sem limite).

    Returns:
        Lista consolidada de todos os itens paginados.
    """
    params = dict(params or {})
    params["per_page"] = 100

    all_items: list = []
    page = 1

    while True:
        params["page"] = page
        resp = github_get(session, url, params)
        if resp is None:
            break

        data = resp.json()

        if result_key:
            items = data.get(result_key, [])
        elif isinstance(data, list):
            items = data
        else:
            logger.debug(f"Resposta inesperada (não é lista nem tem '{result_key}'): {url}")
            break

        if not items:
            break

        all_items.extend(items)

        if max_pages and page >= max_pages:
            break

        if 'rel="next"' not in resp.headers.get("Link", ""):
            break

        page += 1

    return all_items
