#!/usr/bin/env python3
"""
CLI para clonar um repositório no GitHub (conteúdo e configurações principais)

Limitações conhecidas da API do GitHub:
- Segredos (repo/environments/webhooks) não podem ser lidos via API, logo não dá para copiá-los.
- Algumas configurações organizacionais e rulesets avançados podem exigir permissões específicas
  e/ou APIs em preview. Este script tenta o melhor esforço e informa o que não foi possível.

Requer: Python 3.8+
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any, Dict, Optional

import json
import urllib.parse
import urllib.request
import urllib.error


GITHUB_API = os.environ.get("GITHUB_API", "https://api.github.com")
USER_AGENT = "repo-cloner/1.0 (github api)"


class ApiError(RuntimeError):
    def __init__(self, status: int, body: Any):
        super().__init__(f"GitHub API error {status}: {body}")
        self.status = status
        self.body = body


def _req(method: str, path: str, token: str, *, params: Optional[Dict[str, Any]] = None,
         body: Optional[Dict[str, Any]] = None,
         accept: Optional[str] = None) -> Any:
    url = path if path.startswith("http") else f"{GITHUB_API}{path}"
    if params:
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{url}?{q}"

    data = None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": accept or "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    }
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read()
            if not raw:
                return None
            ct = resp.headers.get("Content-Type", "")
            if "application/json" in ct:
                return json.loads(raw.decode("utf-8"))
            return raw.decode("utf-8")
    except urllib.error.HTTPError as e:
        body_txt = e.read().decode("utf-8", errors="replace")
        try:
            body_obj = json.loads(body_txt)
        except Exception:
            body_obj = body_txt
        raise ApiError(e.code, body_obj) from None


def get_authenticated_user(token: str) -> Dict[str, Any]:
    return _req("GET", "/user", token)


def get_repo(owner: str, repo: str, token: str) -> Dict[str, Any]:
    return _req("GET", f"/repos/{owner}/{repo}", token)


def create_repo_like(source: Dict[str, Any], *, owner: str, name: str, token: str,
                     is_org: bool) -> Dict[str, Any]:
    payload = {
        "name": name,
        "description": source.get("description"),
        "homepage": source.get("homepage"),
        # visibilidade
        "private": source.get("private", True),
        "visibility": source.get("visibility", "private"),
        # features
        "has_issues": source.get("has_issues", True),
        "has_wiki": source.get("has_wiki", False),
        "has_projects": source.get("has_projects", False),  # pode ser ignorado em algumas contas
        # merge settings
        "allow_squash_merge": source.get("allow_squash_merge", True),
        "allow_merge_commit": source.get("allow_merge_commit", True),
        "allow_rebase_merge": source.get("allow_rebase_merge", True),
        "delete_branch_on_merge": source.get("delete_branch_on_merge", False),
        "allow_auto_merge": source.get("allow_auto_merge", False),
        "allow_update_branch": source.get("allow_update_branch", False),
        "use_squash_pr_title_as_default": source.get("use_squash_pr_title_as_default", False),
        # disable init so que possamos importar conteúdo depois
        "auto_init": False,
    }

    if is_org:
        repo = _req("POST", f"/orgs/{owner}/repos", token, body=payload)
    else:
        repo = _req("POST", "/user/repos", token, body=payload)

    # security_and_analysis (melhor esforço)
    if source.get("security_and_analysis"):
        try:
            _req(
                "PATCH",
                f"/repos/{owner}/{name}",
                token,
                body={
                    "security_and_analysis": source["security_and_analysis"],
                },
            )
        except ApiError:
            # alguns planos/instâncias não permitem setar por API
            pass
    return repo


def copy_topics(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str) -> None:
    topics = _req("GET", f"/repos/{src_owner}/{src_repo}/topics", token,
                  accept="application/vnd.github.mercy-preview+json")
    names = topics.get("names", [])
    if names:
        _req("PUT", f"/repos/{dst_owner}/{dst_repo}/topics", token,
             accept="application/vnd.github.mercy-preview+json",
             body={"names": names})


def copy_actions_permissions(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str) -> None:
    try:
        perms = _req("GET", f"/repos/{src_owner}/{src_repo}/actions/permissions", token)
        _req("PUT", f"/repos/{dst_owner}/{dst_repo}/actions/permissions", token, body=perms)
    except ApiError:
        # Não disponível para todas as contas/plans
        pass

    # Allowed actions (if available)
    try:
        allowed = _req("GET", f"/repos/{src_owner}/{src_repo}/actions/permissions/selected-actions", token)
        _req("PUT", f"/repos/{dst_owner}/{dst_repo}/actions/permissions/selected-actions", token, body=allowed)
    except ApiError:
        pass


def copy_repo_variables(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str) -> None:
    try:
        vars_resp = _req("GET", f"/repos/{src_owner}/{src_repo}/actions/variables", token)
        for v in vars_resp.get("variables", []):
            _req(
                "POST",
                f"/repos/{dst_owner}/{dst_repo}/actions/variables",
                token,
                body={"name": v["name"], "value": v.get("value", "")},
            )
    except ApiError:
        pass


def copy_environments(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str) -> None:
    try:
        envs = _req("GET", f"/repos/{src_owner}/{src_repo}/environments", token)
    except ApiError:
        return

    for env in envs.get("environments", []):
        name = env["name"]
        reviewers = env.get("reviewers") or []
        deployment_branch_policy = env.get("deployment_branch_policy")
        protection_rules = []
        if reviewers:
            protection_rules.append({"type": "required_reviewers", "reviewers": reviewers})
        if deployment_branch_policy:
            protection_rules.append({
                "type": "branch_policy",
                "branch_policy": deployment_branch_policy,
            })
        # cria/atualiza ambiente destino
        try:
            _req(
                "PUT",
                f"/repos/{dst_owner}/{dst_repo}/environments/{urllib.parse.quote(name, safe='')}",
                token,
                body={"protection_rules": protection_rules},
            )
        except ApiError:
            # segue com o restante mesmo se falhar uma env
            pass

        # copiar variáveis do ambiente
        try:
            vars_resp = _req(
                "GET",
                f"/repos/{src_owner}/{src_repo}/environments/{urllib.parse.quote(name, safe='')}/variables",
                token,
            )
            for v in vars_resp.get("variables", []):
                _req(
                    "POST",
                    f"/repos/{dst_owner}/{dst_repo}/environments/{urllib.parse.quote(name, safe='')}/variables",
                    token,
                    body={"name": v["name"], "value": v.get("value", "")},
                )
        except ApiError:
            pass

        # Segredos do ambiente: impossível copiar (não legíveis)


def copy_branch_protections(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str) -> None:
    # lista branches e checa os protegidos
    page = 1
    per_page = 100
    branches = []
    while True:
        chunk = _req("GET", f"/repos/{src_owner}/{src_repo}/branches", token, params={"page": page, "per_page": per_page})
        if not chunk:
            break
        branches.extend(chunk)
        if len(chunk) < per_page:
            break
        page += 1

    for br in branches:
        name = br.get("name")
        if not br.get("protected"):
            continue
        try:
            prot = _req("GET", f"/repos/{src_owner}/{src_repo}/branches/{urllib.parse.quote(name, safe='')}/protection", token)
        except ApiError:
            continue

        # monta payload conforme API de proteção
        payload = {
            "required_status_checks": prot.get("required_status_checks"),
            "enforce_admins": prot.get("enforce_admins", {}).get("enabled", False),
            "required_pull_request_reviews": prot.get("required_pull_request_reviews"),
            "restrictions": prot.get("restrictions"),
            "required_linear_history": prot.get("required_linear_history", {}).get("enabled", False),
            "allow_force_pushes": prot.get("allow_force_pushes", {}).get("enabled", False),
            "allow_deletions": prot.get("allow_deletions", {}).get("enabled", False),
            "block_creations": prot.get("block_creations", {}).get("enabled", False),
            "required_conversation_resolution": prot.get("required_conversation_resolution", {}).get("enabled", False),
            "lock_branch": prot.get("lock_branch", {}).get("enabled", False),
        }

        # required_status_checks must include 'strict' and 'contexts' only
        rsc = payload.get("required_status_checks")
        if rsc:
            payload["required_status_checks"] = {
                "strict": rsc.get("strict", False),
                "contexts": rsc.get("contexts", []),
            }

        try:
            _req(
                "PUT",
                f"/repos/{dst_owner}/{dst_repo}/branches/{urllib.parse.quote(name, safe='')}/protection",
                token,
                body=payload,
            )
        except ApiError as e:
            # Continua nas demais branches
            print(f"Aviso: falha ao aplicar proteção na branch {name}: {e}")


def copy_webhooks(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str) -> None:
    try:
        hooks = _req("GET", f"/repos/{src_owner}/{src_repo}/hooks", token)
    except ApiError:
        return
    for h in hooks:
        cfg = h.get("config", {})
        # Não é possível ler o campo 'secret' do webhook; então não copiamos.
        cfg.pop("secret", None)
        payload = {
            "name": h.get("name", "web"),
            "config": cfg,
            "events": h.get("events", ["push"]),
            "active": h.get("active", True),
        }
        try:
            _req("POST", f"/repos/{dst_owner}/{dst_repo}/hooks", token, body=payload)
        except ApiError as e:
            print(f"Aviso: não foi possível criar webhook {cfg.get('url')}: {e}")


def import_content_via_importer(src_owner: str, src_repo: str, dst_owner: str, dst_repo: str, token: str, token_owner_login: str) -> bool:
    """Tenta importar conteúdo do repo fonte usando GitHub Importer.

    Retorna True se iniciado com sucesso (não necessariamente concluído), False caso contrário.
    """
    vcs_url = f"https://github.com/{src_owner}/{src_repo}.git"
    body = {
        "vcs": "git",
        "vcs_url": vcs_url,
        # For private repos, try PAT-based auth for importer
        "vcs_username": token_owner_login,
        "vcs_password": token,
    }
    try:
        _req("PUT", f"/repos/{dst_owner}/{dst_repo}/import", token, body=body)
    except ApiError as e:
        print(f"Aviso: importador não iniciou ({e}). Você pode fazer push manual depois.")
        return False

    # Poll até completar ou falhar (timeout curto)
    for _ in range(60):
        time.sleep(2)
        try:
            status = _req("GET", f"/repos/{dst_owner}/{dst_repo}/import", token)
        except ApiError:
            break
        s = (status or {}).get("status")
        if s in {"complete", "authentication_required", "failed", "error"}:
            print(f"Import status: {s}")
            return s == "complete"
    return False


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Clona repo do GitHub com configurações")
    p.add_argument("pat", help="Personal Access Token (ou use env GITHUB_TOKEN)")
    p.add_argument("source_repo", help="Nome do repositório fonte (ex.: repo-fonte)")
    p.add_argument("new_repo", help="Nome do novo repositório (ex.: repo-destino)")
    p.add_argument("--org", dest="org", default=None,
                   help="Organização. Se omitido, usa o usuário autenticado")
    p.add_argument("--no-import", dest="no_import", action="store_true",
                   help="Não tentar importar conteúdo; apenas cria e copia settings")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    token = args.pat or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Erro: informe o PAT na linha de comando ou via GITHUB_TOKEN")
        return 2

    me = get_authenticated_user(token)
    me_login = me.get("login")

    owner = args.org or me_login
    is_org = args.org is not None

    # tenta ler o repo fonte (assume mesmo owner)
    try:
        src = get_repo(owner, args.source_repo, token)
    except ApiError as e:
        print(f"Erro: não consegui ler o repositório fonte {owner}/{args.source_repo}: {e}")
        return 1

    # cria repo destino
    try:
        create_repo_like(src, owner=owner, name=args.new_repo, token=token, is_org=is_org)
    except ApiError as e:
        print(f"Erro: não consegui criar o repositório {owner}/{args.new_repo}: {e}")
        return 1

    # copiar tópicos
    try:
        copy_topics(owner, args.source_repo, owner, args.new_repo, token)
    except ApiError:
        pass

    # permissões do Actions
    copy_actions_permissions(owner, args.source_repo, owner, args.new_repo, token)

    # variáveis e ambientes
    copy_repo_variables(owner, args.source_repo, owner, args.new_repo, token)
    copy_environments(owner, args.source_repo, owner, args.new_repo, token)

    # proteções de branch
    copy_branch_protections(owner, args.source_repo, owner, args.new_repo, token)

    # webhooks (sem secret)
    copy_webhooks(owner, args.source_repo, owner, args.new_repo, token)

    # importar conteúdo (opcional)
    if not args.no_import:
        ok = import_content_via_importer(owner, args.source_repo, owner, args.new_repo, token, me_login)
        if not ok:
            print("Atenção: conteúdo não importado automaticamente. Faça push manual se necessário.")

    # Avisos finais sobre limitações
    print("Concluído (melhor esforço). Limitações: segredos não são copiáveis pela API.")
    print(f"Destino: https://github.com/{owner}/{args.new_repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

