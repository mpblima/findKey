def detect_language_by_files(repo_full_name, github_token=None):
    import argparse
    import json
    import sys

    import requests

    """
    Detecta linguagem do projeto pelo conteúdo do repositório:
    - Java: pom.xml na raiz
    - Node (TypeScript/JavaScript): package.json na raiz
    - C#: arquivos .csproj ou .cs em qualquer lugar
    - Caso contrário: 'Desconhecido'
    """
    # Busca todas as branches
    headers = {'Accept': 'application/vnd.github+json'}
    if github_token:
        headers['Authorization'] = f'token {github_token}'
    branches_url = f'https://api.github.com/repos/{repo_full_name}/branches'
    resp_branches = requests.get(branches_url, headers=headers)
    if resp_branches.status_code != 200:
        return 'Desconhecido'
    branches = resp_branches.json()
    for branch in branches:
        branch_name = branch['name']
        # Verifica arquivos na raiz da branch
        api_url = (
            f'https://api.github.com/repos/{repo_full_name}/contents/?ref={branch_name}'
        )
        resp = requests.get(api_url, headers=headers)
        if resp.status_code != 200:
            continue
        files = resp.json()
        names = [f['name'] for f in files if f['type'] == 'file']
        if 'pom.xml' in names:
            return 'Java'
        if 'package.json' in names:
            return 'Node'
        # Busca por .csproj ou .cs em todo o repo (até 1000 arquivos) na branch
            search_url = (
                f'https://api.github.com/search/code?q=repo:{repo_full_name}+'
                f'extension:csproj+branch:{branch_name}'
            )
            resp_csproj = requests.get(search_url, headers=headers)
            if (
                resp_csproj.status_code == 200 and
                resp_csproj.json().get('total_count', 0) > 0
            ):
                return 'C#'
            search_url_cs = (
                f'https://api.github.com/search/code?q=repo:{repo_full_name}+'
                f'extension:cs+branch:{branch_name}'
            )
            resp_cs = requests.get(search_url_cs, headers=headers)
            if (
                resp_cs.status_code == 200 and
                resp_cs.json().get('total_count', 0) > 0
            ):
                return 'C#'
        return 'Desconhecido'
    import requests
    headers = {'Accept': 'application/vnd.github+json'}
    if github_token:
        headers['Authorization'] = f'token {github_token}'
    api_url = f'https://api.github.com/repos/{repo_full_name}/contents/'
    # Verifica arquivos na raiz
    resp = requests.get(api_url, headers=headers)
    if resp.status_code != 200:
        return 'Desconhecido'
    files = resp.json()
    names = [f['name'] for f in files if f['type'] == 'file']
    if 'pom.xml' in names:
        return 'Java'
    if 'package.json' in names:
        return 'Node'
    # Busca por .csproj ou .cs em todo o repo (até 1000 arquivos)
    search_url = f'https://api.github.com/search/code?q=repo:{repo_full_name}+extension:csproj'
    resp_csproj = requests.get(search_url, headers=headers)
    if resp_csproj.status_code == 200 and resp_csproj.json().get('total_count', 0) > 0:
        return 'C#'
    search_url_cs = f'https://api.github.com/search/code?q=repo:{repo_full_name}+extension:cs'
    resp_cs = requests.get(search_url_cs, headers=headers)
    if resp_cs.status_code == 200 and resp_cs.json().get('total_count', 0) > 0:
        return 'C#'
    return 'Desconhecido'
import argparse
import json
import sys

import requests


def get_repos_by_topic(topic, github_token=None, debug=False, org=None):
    headers = {'Accept': 'application/vnd.github+json'}
    if github_token:
        headers['Authorization'] = f'token {github_token}'
    repos = []
    page = 1
    per_page = 100
    if not org:
        print('Organização (--org) é obrigatória.')
        sys.exit(1)
    api_url = 'https://api.github.com'
    while True:
        url = f'{api_url}/orgs/{org}/repos?per_page={per_page}&page={page}'
        if debug:
            print(f"[DEBUG] URL: {url}")
        resp = requests.get(url, headers=headers)
        if debug:
            print(f"[DEBUG] Status: {resp.status_code}")
            try:
                print(f"[DEBUG] Partial response: {resp.json() if resp.status_code == 200 else resp.text}")
            except Exception as e:
                print(f"[DEBUG] Erro ao decodificar resposta: {e}")
        if resp.status_code != 200:
            print(f"Erro ao buscar repositórios: {resp.status_code} - {resp.text}")
            sys.exit(1)
        items = resp.json()
        if not items:
            break
        for repo in items:
            if topic:
                topics = repo.get('topics', [])
                if topic not in topics:
                    continue
            # Detecta linguagem pelo conteúdo do repositório
            language = detect_language_by_files(repo['full_name'], github_token)
            repos.append({
                'name': repo['full_name'],
                'url': repo['html_url'],
                'archived': repo.get('archived', False),
                'language': language
            })
        if len(items) < per_page:
            break
        page += 1
    return repos

def main():
    parser = argparse.ArgumentParser(
        description='Busca repositórios em uma organização do GitHub.',
        usage='python %(prog)s --token <TOKEN> --org <ORG> --topic <TOPICO> [--output <ARQUIVO.json>] [--ativos|--arquivados] [--linguagem <LANG>] [--debug]'
    )
    parser.add_argument('--token', required=True, help='Personal Access Token (PAT) *Obrigatorio')
    parser.add_argument('--org', required=True, help='Nome da organização (ex: Maersk-Global) *obrigatorio')
    parser.add_argument('--topic', help='Nome do tópico a buscar (opcional)')
    parser.add_argument('--output', '-o', help='Arquivo de saída JSON (opcional)')
    parser.add_argument('--ativos', action='store_true', help='Filtrar apenas repositórios ativos (não arquivados)')
    parser.add_argument('--arquivados', action='store_true', help='Filtrar apenas repositórios arquivados')
    parser.add_argument('--linguagem', help='Filtrar por linguagem (ex: Python, Java)')
    parser.add_argument('--debug', action='store_true', help='Exibe informações de debug das requisições')

    if len(sys.argv) == 1:
        parser.print_help(sys.stderr)
        print('\nExemplo de uso:')
        print('  python Find_github_repos_by_topic.py --token SEU_TOKEN --org Maersk-Global --topic anl-code-metrics --ativos --linguagem Python --output resultado.json')
        sys.exit(1)

    args = parser.parse_args()
    repos = get_repos_by_topic(
        topic=args.topic,
        github_token=args.token,
        debug=args.debug,
        org=args.org
    )

    # Filtros
    if args.ativos:
        repos = [r for r in repos if not r['archived']]
    elif args.arquivados:
        repos = [r for r in repos if r['archived']]
    if args.linguagem:
        repos = [r for r in repos if (r['language'] or '').lower() == args.linguagem.lower()]

    total = len(repos)
    ativos = [r for r in repos if not r['archived']]
    inativos = [r for r in repos if r['archived']]
    linguagens = {}
    for r in repos:
        lang = r['language'] or 'Desconhecida'
        linguagens[lang] = linguagens.get(lang, 0) + 1

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            json.dump({
                'total': total,
                'ativos': len(ativos),
                'arquivados': len(inativos),
                'linguagens': linguagens,
                'repos': repos
            }, f, ensure_ascii=False, indent=2)
        print(f"\nSaída salva em {args.output}")
    else:
        print(f"Total de repositórios encontrados: {total}")
        print(f"Ativos: {len(ativos)} | Arquivados: {len(inativos)}\n")
        print("Contagem por linguagem:")
        for lang, count in linguagens.items():
            print(f"  {lang}: {count}")
        print()
        for repo in repos:
            status = 'ATIVO' if not repo['archived'] else 'ARQUIVADO'
            print(f"{repo['name']}: {repo['url']} [{status}] | Linguagem: {repo['language']}")

if __name__ == '__main__':
    main()
