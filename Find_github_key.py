#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
find_github_key.py

Filtra repos por prefixo: Alianca, alianca, anl, anl-
Checa:
  - Organization secret & variable (se --org for informado)
  - Repository secret & variable (quando você tiver admin)
  - Referências à secret SOMENTE em:
      * Workflows: .github/workflows/*.yml|yaml, azure-pipelines.yml|yaml
      * Arquivos: .json, .yml, .yaml, .properties

STDOUT:
  <owner>/<repo>
  ...
  ------------------------------------------------------------
  <owner>/<repo> TEM (secret_repo|variable_repo|workflow|json|yaml|properties)
  <owner>/<repo> Nao tem permissao

JSON (--save-json): SOMENTE repos com referência em arquivos (workflow/json/yaml/properties),
inclui caminhos e status de org/repo secret/variable.

Uso:
  python find_github_key.py --token <PAT> --secret <secret> --org <github org> --save-json <file.json> --progress
"""

import argparse
import base64
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

GITHUB_API = "https://api.github.com"
PREFIXES = ("alianca", "anl", "anl-", "alianca-", "sls", "sls-")  # usamos lowercase no nome do repo

# ---------- HTTP helpers ----------
def gh_headers(token: str):
    return {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "repos-secret-deep-scan-filtered"
    }

def gh_get(url: str, token: str, params=None) -> requests.Response:
    resp = requests.get(url, headers=gh_headers(token), params=params, timeout=30)
    if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
        reset = int(resp.headers.get("X-RateLimit-Reset", "0"))
        wait_for = max(reset - int(time.time()), 1)
        time.sleep(wait_for)
        resp = requests.get(url, headers=gh_headers(token), params=params, timeout=30)
    return resp

def paginate(url: str, token: str, params=None):
    while url:
        resp = gh_get(url, token, params=params)
        if resp.status_code >= 400:
            raise RuntimeError(f"Falha ao paginar {url}: {resp.status_code} {resp.text}")
        yield resp.json()
        link = resp.headers.get("Link", "")
        next_url = None
        if link:
            for part in link.split(","):
                if 'rel="next"' in part:
                    next_url = part[part.find("<")+1:part.find(">")]
                    break
        url = next_url
        params = None

def log_progress(enabled: bool, msg: str):
    if enabled:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()

# ---------- Org-level checks ----------
def check_org_secret(org: str, secret: str, token: str):
    """200 FOUND / 404 NOT_FOUND / 403 NO_PERMISSION"""
    r = gh_get(f"{GITHUB_API}/orgs/{org}/actions/secrets/{secret}", token)
    if r.status_code == 200:
        return "FOUND"
    if r.status_code == 404:
        return "NOT_FOUND"
    if r.status_code == 403:
        return "NO_PERMISSION"
    return f"ERROR_{r.status_code}"

def check_org_variable(org: str, varname: str, token: str):
    """200 FOUND / 404 NOT_FOUND / 403 NO_PERMISSION"""
    r = gh_get(f"{GITHUB_API}/orgs/{org}/actions/variables/{varname}", token)
    if r.status_code == 200:
        return "FOUND"
    if r.status_code == 404:
        return "NOT_FOUND"
    if r.status_code == 403:
        return "NO_PERMISSION"
    return f"ERROR_{r.status_code}"

# ---------- Repo listing & perms ----------
def test_token(token: str):
    r = gh_get(f"{GITHUB_API}/user", token)
    if r.status_code != 200:
        raise SystemExit(f"Token inválido: {r.status_code} {r.text}")

def list_accessible_repos(token: str):
    """ /user/repos com affiliation=owner,collaborator,organization_member """
    url = f"{GITHUB_API}/user/repos"
    repos = []
    params = {
        "per_page": 100,
        "affiliation": "owner,collaborator,organization_member",
        "visibility": "all",
        "sort": "full_name",
        "direction": "asc",
    }
    for page in paginate(url, token, params=params):
        repos.extend(page)
    return repos

def should_scan_repo(repo_name: str) -> bool:
    return repo_name.lower().startswith(PREFIXES)

def has_admin(owner: str, repo: str, token: str) -> bool:
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}", token)
    if r.status_code != 200:
        return False
    perms = (r.json().get("permissions") or {})
    return bool(perms.get("admin"))

# ---------- Repo-level secrets/variables ----------
def repo_has_secret(owner: str, repo: str, secret: str, token: str) -> bool:
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}/actions/secrets/{secret}", token)
    return r.status_code == 200

def repo_has_variable(owner: str, repo: str, varname: str, token: str) -> bool:
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}/actions/variables/{varname}", token)
    return r.status_code == 200

# ---------- Tree & blob ----------
def get_default_branch(owner: str, repo: str, token: str):
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}", token)
    if r.status_code != 200:
        return None
    return r.json().get("default_branch")

def get_ref_sha(owner: str, repo: str, token: str, branch: str):
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}/git/refs/heads/{branch}", token)
    if r.status_code != 200:
        return None
    return r.json()["object"]["sha"]

def get_tree(owner: str, repo: str, token: str, ref: str):
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/{ref}?recursive=1", token)
    if r.status_code != 200:
        return None
    return r.json()  # {tree: [...], truncated: bool}

def get_blob(owner: str, repo: str, token: str, sha: str):
    r = gh_get(f"{GITHUB_API}/repos/{owner}/{repo}/git/blobs/{sha}", token)
    if r.status_code != 200:
        return None
    data = r.json()
    if data.get("encoding") == "base64":
        try:
            return base64.b64decode(data["content"])
        except Exception:
            return None
    return None

def is_text_content(b: bytes) -> bool:
    return b is not None and (b.find(b"\x00") == -1)

# ---------- Scannable paths & search ----------
def is_workflow_path(path: str) -> bool:
    p = path.lower()
    return (
        (p.startswith(".github/workflows/") and (p.endswith(".yml") or p.endswith(".yaml")))
        or p.endswith("azure-pipelines.yml") or p.endswith("azure-pipelines.yaml")
    )

def is_json_yaml_props(path: str) -> str | None:
    p = path.lower()
    if p.endswith(".json"):
        return "json"
    if p.endswith(".yml") or p.endswith(".yaml"):
        return "yaml"
    if p.endswith(".properties"):
        return "properties"
    return None

def search_patterns(text: str, secret_name: str) -> bool:
    """
    Case-insensitive por:
      - secrets.<SECRET_NAME>
      - ${{ secrets.<SECRET_NAME> }}
      - literal do nome da secret (ex.: SENDGRID_API_KEY)
    """
    t = text.lower()
    name = secret_name.lower()
    return (f"secrets.{name}" in t) or (f"${{{{ secrets.{name}" in t) or (name in t)

# ---------- Scanner ----------
def scan_repo(owner: str, name: str, token: str, secret: str, max_bytes: int, debug: bool, progress: bool, counter: list, total: int):
    full = f"{owner}/{name}"
    result = {
        "full": full,
        "secret_repo": False,
        "variable_repo": False,
        "workflow_refs": [],
        "json_refs": [],
        "yaml_refs": [],
        "properties_refs": [],
        "no_admin": False,
        "truncated": False,
        "error": None
    }
    try:
        admin = has_admin(owner, name, token)
        if not admin:
            result["no_admin"] = True
        else:
            if repo_has_secret(owner, name, secret, token):
                result["secret_repo"] = True
            if repo_has_variable(owner, name, secret, token):
                result["variable_repo"] = True

        default_branch = get_default_branch(owner, name, token)
        if not default_branch:
            # progress
            counter[0] += 1
            log_progress(progress, f"[{counter[0]}/{total}] {full} (sem default branch)")
            return result

        sha = get_ref_sha(owner, name, token, default_branch)
        if not sha:
            counter[0] += 1
            log_progress(progress, f"[{counter[0]}/{total}] {full} (sem SHA)")
            return result

        tree = get_tree(owner, name, token, sha)
        if not tree or "tree" not in tree:
            counter[0] += 1
            log_progress(progress, f"[{counter[0]}/{total}] {full} (sem árvore)")
            return result

        result["truncated"] = bool(tree.get("truncated", False))

        for item in tree["tree"]:
            if item.get("type") != "blob":
                continue
            path = item.get("path", "")
            size = item.get("size", 0) or 0

            # Só workflows e arquivos json/yaml/properties
            kind = is_json_yaml_props(path)
            is_workflow = is_workflow_path(path)
            if not (is_workflow or kind):
                continue

            if size > max_bytes:
                if debug:
                    sys.stderr.write(f"[DEBUG] Pulando {full}:{path} (>{max_bytes} bytes)\n")
                continue

            blob = get_blob(owner, name, token, item["sha"])
            if not blob or not is_text_content(blob):
                continue

            try:
                text = blob.decode("utf-8", errors="replace")
            except Exception:
                continue

            if search_patterns(text, secret):
                if is_workflow:
                    result["workflow_refs"].append(path)
                else:
                    if kind == "json":
                        result["json_refs"].append(path)
                    elif kind == "yaml":
                        result["yaml_refs"].append(path)
                    elif kind == "properties":
                        result["properties_refs"].append(path)

        # dedup & sort
        result["workflow_refs"]   = sorted(set(result["workflow_refs"]))
        result["json_refs"]       = sorted(set(result["json_refs"]))
        result["yaml_refs"]       = sorted(set(result["yaml_refs"]))
        result["properties_refs"] = sorted(set(result["properties_refs"]))

        return result

    except Exception as e:
        result["error"] = str(e)
        if debug:
            sys.stderr.write(f"[DEBUG] Erro em {full}: {e}\n")
        return result
    finally:
        counter[0] += 1
        found_any = (
            result["secret_repo"] or result["variable_repo"] or
            result["workflow_refs"] or result["json_refs"] or
            result["yaml_refs"] or result["properties_refs"]
        )
        tag = "OK" if found_any else "..."
        log_progress(progress, f"[{counter[0]}/{total}] {full} {tag}")

# ---------- Main ----------
def main():
    ap = argparse.ArgumentParser(description="Scan org/repo secrets+variables e referências em workflows/json/yaml/properties (filtrado por prefixo).")
    ap.add_argument("--token", required=True, help="Personal Access Token (PAT)")
    ap.add_argument("--secret", default="SENDGRID_API_KEY", help="Nome da secret/variable (padrão: SENDGRID_API_KEY)")
    ap.add_argument("--org", help="Slug da organização para checar org secret/variable (ex.: Maersk-Global)")
    ap.add_argument("--max-bytes", type=int, default=262144, help="Tamanho máximo por arquivo (padrão: 256 KiB)")
    ap.add_argument("--workers", type=int, default=8, help="Paralelismo (padrão: 8)")
    ap.add_argument("--progress", action="store_true", help="Mostra progresso em tempo real (stderr)")
    ap.add_argument("--debug", action="store_true", help="Mensagens de depuração (stderr)")
    ap.add_argument("--save-json", help="Salvar hits em JSON (somente repos com referência em arquivos)")
    args = ap.parse_args()

    token = args.token.strip().strip('"').strip("'")
    secret = args.secret

    # token OK?
    test_token(token)

    # Org checks (opcionais)
    org_info = None
    if args.org:
        log_progress(args.progress, f"[ORG] Checando org secret/variable para '{args.org}'...")
        org_secret_status = check_org_secret(args.org, secret, token)
        org_var_status    = check_org_variable(args.org, secret, token)
        org_info = {
            "org": args.org,
            "org_secret_status": org_secret_status,
            "org_variable_status": org_var_status
        }
        # (Não imprime em STDOUT para não quebrar o formato. Vai para JSON.)

    # Listar repos
    log_progress(args.progress, "[REPOS] Listando repositórios acessíveis...")
    repos_all = list_accessible_repos(token)
    log_progress(args.progress, f"[REPOS] Total acessíveis: {len(repos_all)}")

    # filtrar por prefixo
    repos = [r for r in repos_all if should_scan_repo(r["name"])]
    repos.sort(key=lambda x: x["full_name"].lower())
    log_progress(args.progress, f"[REPOS] Após filtro por prefixo: {len(repos)}")

    # 1) STDOUT: imprimir todos os repos filtrados
    for r in repos:
        print(r["full_name"])

    # 2) divisória
    print("-" * 60)

    # 3) scan paralelo
    results = []
    total = len(repos)
    counter = [0]  # mutável para progress
    if total > 0:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futures = []
            for r in repos:
                owner = r["owner"]["login"]
                name  = r["name"]
                futures.append(ex.submit(scan_repo, owner, name, token, secret, args.max_bytes, args.debug, args.progress, counter, total))
            for fut in as_completed(futures):
                results.append(fut.result())

    results.sort(key=lambda x: x["full"].lower())

    # 4) STDOUT: TEM / Nao tem permissao
    for res in results:
        full = res["full"]
        found_file_refs = bool(res["workflow_refs"] or res["json_refs"] or res["yaml_refs"] or res["properties_refs"])
        found_any = res["secret_repo"] or res["variable_repo"] or found_file_refs
        if found_any:
            tags = []
            if res["secret_repo"]:
                tags.append("secret_repo")
            if res["variable_repo"]:
                tags.append("variable_repo")
            if res["workflow_refs"]:
                tags.append("workflow")
            if res["json_refs"]:
                tags.append("json")
            if res["yaml_refs"]:
                tags.append("yaml")
            if res["properties_refs"]:
                tags.append("properties")
            print(f"{full} TEM ({','.join(tags)})")
        else:
            if res["no_admin"]:
                print(f"{full} Nao tem permissao")

    # 5) JSON: SOMENTE repos com referência em arquivos
    if args.save_json:
        hits = []
        for res in results:
            if res["workflow_refs"] or res["json_refs"] or res["yaml_refs"] or res["properties_refs"]:
                hits.append({
                    "repo": res["full"],
                    "references": {
                        "workflow": res["workflow_refs"],
                        "json": res["json_refs"],
                        "yaml": res["yaml_refs"],
                        "properties": res["properties_refs"],
                    },
                    "repo_secret": res["secret_repo"],
                    "repo_variable": res["variable_repo"],
                    "truncated_tree": res["truncated"],
                })
        out = {
            "secret_or_variable": secret,
            "org": org_info or {},
            "scanned_repos": len(repos),
            "hits_count": len(hits),
            "hits": hits
        }
        try:
            with open(args.save_json, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=2, ensure_ascii=False)
        except Exception as e:
            sys.stderr.write(f"[WARN] Falha ao salvar JSON em {args.save_json}: {e}\n")

if __name__ == "__main__":
    main()
