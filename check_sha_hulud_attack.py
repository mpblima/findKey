import argparse
import base64
import json
import sys
from typing import List

import requests


def get_github_repos(org: str, token: str) -> List[dict]:
    """Busca todos os repositórios da organização."""
    repos = []
    page = 1
    headers = {"Authorization": f"token {token}"}
    while True:
        url = (
            f"https://api.github.com/orgs/{org}/repos?per_page=100&page={page}"
        )
        resp = requests.get(url, headers=headers)
        if resp.status_code != 200:
            print(f"Erro ao buscar repositórios: {resp.text}")
            sys.exit(1)
        data = resp.json()
        if not data:
            break
        repos.extend(data)
        page += 1
    return repos


def get_file_content(repo_full_name: str, path: str, token: str):
    """Busca o conteúdo de um arquivo em um repositório."""
    url = f"https://api.github.com/repos/{repo_full_name}/contents/{path}"
    headers = {"Authorization": f"token {token}"}
    resp = requests.get(url, headers=headers)
    if resp.status_code == 200:
        content = resp.json().get("content", "")
        return base64.b64decode(content).decode("utf-8")
    return None


def find_node_project(repo_full_name: str, token: str):
    """Verifica se o repositório é Node.js (possui package.json na raiz)."""
    content = get_file_content(repo_full_name, "package.json", token)
    return content is not None


def load_impacted_packages(path: str) -> List[str]:
    """Carrega a lista de pacotes vulneráveis de um arquivo."""
    with open(path, "r", encoding="utf-8") as f:
        return [
            line.strip() for line in f
            if line.strip() and not line.startswith("#")
        ]


def check_vulnerable_packages(pkg_json: str, impacted: List[str]):
    """Verifica se há pacotes vulneráveis no package.json."""
    found = []
    try:
        data = json.loads(pkg_json)
        for dep_type in [
            "dependencies",
            "devDependencies",
            "optionalDependencies"
        ]:
            deps = data.get(dep_type, {})
            for pkg in deps:
                if pkg in impacted:
                    found.append(pkg)
    except Exception as e:
        print(f"Erro ao analisar package.json: {e}")
    return found


def check_pipeline_files(repo_full_name: str, token: str):
    """Procura comandos npm install inseguros em arquivos de pipeline."""
    pipeline_paths = [
        ".github/workflows/",
        ".gitlab-ci.yml",
        "azure-pipelines.yml",
        ".circleci/config.yml"
    ]
    findings = []
    for path in pipeline_paths:
        if path.endswith("/"):
            url = (
                f"https://api.github.com/repos/{repo_full_name}/contents/"
                f"{path}"
            )
            headers = {"Authorization": f"token {token}"}
            resp = requests.get(url, headers=headers)
            if resp.status_code == 200:
                for file in resp.json():
                    if file["type"] == "file":
                        content = get_file_content(
                            repo_full_name, file["path"], token
                        )
                        if (
                            content and "npm install" in content and
                            "--dry-run" not in content
                        ):
                            findings.append(file["path"])
        else:
            content = get_file_content(repo_full_name, path, token)
            if (
                content and "npm install" in content and
                "--dry-run" not in content
            ):
                findings.append(path)
    return findings


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Verifica vulnerabilidade Sha-Hulud em repositórios Node.js "
            "de uma organização do GitHub."
        )
    )
    parser.add_argument(
        "--token", required=True, help="GitHub Personal Access Token"
    )
    parser.add_argument(
        "--org", required=True, help="Nome da organização no GitHub"
    )

    parser.add_argument(
        "--impacted", default="impacted_packages.txt",
        help="Arquivo com lista de pacotes vulneráveis"
    )
    parser.add_argument(
        "--report-file", default="sha_hulud_report.txt",
        help="Nome do arquivo de saída do relatório"
    )
    parser.add_argument(
        "--only-vulnerable", action="store_true",
        help="Se definido, gera relatório apenas para repositórios com vulnerabilidades"
    )

    if len(sys.argv) == 1:
        parser.print_help(sys.stderr)
        sys.exit(1)

    args = parser.parse_args()

    impacted = load_impacted_packages(args.impacted)
    repos = get_github_repos(args.org, args.token)
    print(f"Foram encontrados {len(repos)} repositórios.")
    report_lines = [
        f"Relatório de verificação Sha-Hulud - Organização: {args.org}",
        f"Total de repositórios analisados: {len(repos)}",
        ""
    ]

    for repo in repos:
        full_name = repo["full_name"]
        if not find_node_project(full_name, args.token):
            continue
        print(f"\nAnalisando {full_name}...")
        repo_vuln = False
        repo_report = []

        # Verificação de pacotes vulneráveis
        pkg_json = get_file_content(full_name, "package.json", args.token)
        if pkg_json:
            found = check_vulnerable_packages(pkg_json, impacted)
            if found:
                repo_vuln = True
                repo_report.append("*** Nome do repo: " + full_name)
                repo_report.append("*** Tipo de vulnerabilidade: Pacotes vulneráveis no package.json")
                repo_report.append("*** Arquivo: package.json")
                repo_report.append(
                    f"Pacotes vulneráveis encontrados: {', '.join(found)}"
                )
                fix = (
                    "Sugestão de correção: Atualize ou remova os pacotes vulneráveis "
                    "listados acima no package.json. Execute 'npm audit fix' e revise "
                    "manualmente as dependências."
                )
                repo_report.append(fix)
                print(f"[!] {full_name}: Pacotes vulneráveis encontrados em package.json!")
                print(fix)
            else:
                if not args.only_vulnerable:
                    repo_report.append("*** Nome do repo: " + full_name)
                    repo_report.append("Nenhum pacote vulnerável encontrado no package.json.")
        else:
            if not args.only_vulnerable:
                repo_report.append("*** Nome do repo: " + full_name)
                repo_report.append("package.json não encontrado.")

        # Verificação de pipelines inseguros
        pipelines = check_pipeline_files(full_name, args.token)
        if pipelines:
            repo_vuln = True
            repo_report.append("*** Nome do repo: " + full_name)
            repo_report.append("*** Tipo de vulnerabilidade: Uso inseguro de 'npm install' em pipeline")
            for pipeline_file in pipelines:
                repo_report.append(f"*** Arquivo: {pipeline_file}")
            fix = (
                "Sugestão de correção: Adicione '--dry-run' ao comando 'npm install' "
                "nos pipelines para evitar execuções inseguras."
            )
            repo_report.append(fix)
            print(f"[!] {full_name}: Pipeline(s) com 'npm install' inseguro!")
            print(fix)
        elif not repo_vuln and not args.only_vulnerable:
            repo_report.append("Nenhuma vulnerabilidade de pipeline encontrada.")

        # Adiciona ao relatório final conforme filtro
        if repo_vuln or not args.only_vulnerable:
            report_lines.append("\n".join(repo_report))
            report_lines.append("")

    print("\nVerificação concluída.")
    report_lines.append("\nVerificação concluída.\n")
    with open(args.report_file, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))


if __name__ == "__main__":
    main()
    main()