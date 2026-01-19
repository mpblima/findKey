#!/usr/bin/env bash
set -euo pipefail

# find_github_key.sh
# Uso:
#   bash find_github_key.sh \
#     --token ghp_XXXX \
#     --secret SENDGRID_API_KEY \
#     --org Minha-Org \
#     --prefixes Alianca,alianca,anl,anl- \
#     --workers 8 \
#     --max-bytes 262144 \
#     --save-json resultado.json \
#     --progress

GITHUB_API="https://api.github.com"
TOKEN="${GH_TOKEN:-}"
SECRET="SENDGRID_API_KEY"
ORG=""
PREFIXES="Alianca,alianca,anl,anl-"
MAX_BYTES=262144
PROGRESS=false
SAVE_JSON=""
WORKERS=8   # paralelismo

# ---------- args ----------
while [[ $# -gt 0 ]]; do
  case "$1" in
    --token) TOKEN="$2"; shift 2;;
    --secret) SECRET="$2"; shift 2;;
    --org) ORG="$2"; shift 2;;
    --prefixes) PREFIXES="$2"; shift 2;;
    --max-bytes) MAX_BYTES="$2"; shift 2;;
    --progress) PROGRESS=true; shift;;
    --save-json) SAVE_JSON="$2"; shift 2;;
    --workers) WORKERS="$2"; shift 2;;
    -h|--help)
      echo "Ver opções no cabeçalho do script."; exit 0;;
    *) echo "Arg inválido: $1" >&2; exit 1;;
  esac
done

[[ -z "${TOKEN:-}" ]] && { echo "Erro: use --token ou GH_TOKEN no ambiente." >&2; exit 1; }

# ---------- helpers ----------
hdr() { echo -H "Authorization: token $TOKEN" -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" -H "User-Agent: repo-secret-scan"; }
logp() { $PROGRESS && { echo -e "$@" >&2; } || true; }

b64dec() {
  if echo "" | base64 -d >/dev/null 2>&1; then base64 -d
  else base64 -D
  fi
}

# ---------- valida token ----------
code=$(curl -sS -o /dev/null -w '%{http_code}' "$(hdr[@])" "$GITHUB_API/user")
if [[ "$code" != "200" ]]; then
  echo "Token inválido: HTTP $code" >&2
  curl -sS "$(hdr[@])" "$GITHUB_API/user" >&2 || true
  exit 1
fi

# ---------- org: secrets/variables (opcional) ----------
ORG_SECRET_STATUS=""; ORG_VARIABLE_STATUS=""
if [[ -n "$ORG" ]]; then
  logp "[ORG] Checando org secret/variable para '$ORG'..."
  code_s=$(curl -sS -o /dev/null -w '%{http_code}' "$(hdr[@])" "$GITHUB_API/orgs/$ORG/actions/secrets/$SECRET")
  case "$code_s" in 200) ORG_SECRET_STATUS="FOUND";; 404) ORG_SECRET_STATUS="NOT_FOUND";; 403) ORG_SECRET_STATUS="NO_PERMISSION";; *) ORG_SECRET_STATUS="ERROR_$code_s";; esac
  code_v=$(curl -sS -o /dev/null -w '%{http_code}' "$(hdr[@])" "$GITHUB_API/orgs/$ORG/actions/variables/$SECRET")
  case "$code_v" in 200) ORG_VARIABLE_STATUS="FOUND";; 404) ORG_VARIABLE_STATUS="NOT_FOUND";; 403) ORG_VARIABLE_STATUS="NO_PERMISSION";; *) ORG_VARIABLE_STATUS="ERROR_$code_v";; esac
fi

# ---------- lista repositórios ----------
logp "[REPOS] Listando repositórios acessíveis…"
repos_json="[]"; page=1
while :; do
  url="$GITHUB_API/user/repos?per_page=100&page=$page&affiliation=owner,collaborator,organization_member&visibility=all&sort=full_name&direction=asc"
  chunk=$(curl -sS "$(hdr[@])" "$url")
  count=$(jq 'length' <<<"$chunk")
  [[ "$count" -eq 0 ]] && break
  repos_json=$(jq -c --argjson c "$chunk" '. + $c' <<<"$repos_json")
  ((page++))
done
total_all=$(jq 'length' <<<"$repos_json")
logp "[REPOS] Total acessíveis: $total_all"

# ---------- filtra por prefixo ----------
filtered=$(jq -c --arg pref "$PREFIXES" '
  map(select(.name|ascii_downcase|startswith(( $pref|split(",")|map(ascii_downcase))[] )))
' <<<"$repos_json")
total=$(jq 'length' <<<"$filtered")
logp "[REPOS] Após filtro por prefixo: $total"

# 1) imprime todos os repos filtrados (stdout)
jq -r '.[].full_name' <<<"$filtered"
# 2) divisória
echo "------------------------------------------------------------"

# ---------- tmp dirs ----------
WORKDIR="$(mktemp -d)"
RESULTS_DIR="$WORKDIR/results.d"
DONE_FILE="$WORKDIR/done.list"
mkdir -p "$RESULTS_DIR"
: > "$DONE_FILE"

# ---------- scan de um repo (função) ----------
scan_repo() {
  local owner="$1" name="$2" full="$3"
  local srepo=false svar=false nadmin=false truncated=false
  local workflow_refs=() json_refs=() yaml_refs=() props_refs=()

  # perms/admin
  repo_obj=$(curl -sS "$(hdr[@])" "$GITHUB_API/repos/$owner/$name")
  if [[ "$(jq -r '.permissions.admin // false' <<<"$repo_obj")" == "true" ]]; then
    # repo secret/variable
    code_s=$(curl -sS -o /dev/null -w '%{http_code}' "$(hdr[@])" "$GITHUB_API/repos/$owner/$name/actions/secrets/$SECRET")
    [[ "$code_s" == "200" ]] && srepo=true
    code_v=$(curl -sS -o /dev/null -w '%{http_code}' "$(hdr[@])" "$GITHUB_API/repos/$owner/$name/actions/variables/$SECRET")
    [[ "$code_v" == "200" ]] && svar=true
  else
    nadmin=true
  fi

  # default branch & sha
  defb=$(jq -r '.default_branch // empty' <<<"$repo_obj")
  if [[ -n "$defb" ]]; then
    ref=$(curl -sS "$(hdr[@])" "$GITHUB_API/repos/$owner/$name/git/refs/heads/$defb")
    sha=$(jq -r '.object.sha // empty' <<<"$ref")
  else
    sha=""
  fi

  # tree (se houver)
  if [[ -n "$sha" ]]; then
    tree=$(curl -sS "$(hdr[@])" "$GITHUB_API/repos/$owner/$name/git/trees/$sha?recursive=1")
    [[ "$(jq -r '.truncated // false' <<<"$tree")" == "true" ]] && truncated=true

    # pega caminhos candidatos (workflows + json/yaml/properties)
    mapfile -t paths < <(jq -r '.tree[] | select(.type=="blob") | .path' <<<"$tree")
    for path in "${paths[@]}"; do
      low="${path,,}"
      is_workflow=false; kind=""
      if [[ "$low" == .github/workflows/*.yml || "$low" == .github/workflows/*.yaml || "$low" == *azure-pipelines.yml || "$low" == *azure-pipelines.yaml ]]; then
        is_workflow=true
      fi
      if   [[ "$low" == *.json ]]; then kind="json"
      elif [[ "$low" == *.yaml || "$low" == *.yml ]]; then kind="yaml"
      elif [[ "$low" == *.properties ]]; then kind="properties"
      fi
      [[ "$is_workflow" == false && -z "$kind" ]] && continue

      blobsha=$(jq -r --arg p "$path" '.tree[] | select(.path==$p) | .sha' <<<"$tree")
      size=$(jq -r --arg p "$path" '.tree[] | select(.path==$p) | .size // 0' <<<"$tree")
      [[ "$size" -gt "$MAX_BYTES" ]] && continue

      blob=$(curl -sS "$(hdr[@])" "$GITHUB_API/repos/$owner/$name/git/blobs/$blobsha")
      enc=$(jq -r '.encoding // empty' <<<"$blob")
      [[ "$enc" != "base64" ]] && continue

      content=$(jq -r '.content' <<<"$blob" | tr -d '\n' | b64dec || true)
      [[ -z "$content" ]] && continue

      shopt -s nocasematch
      if echo "$content" | grep -qiE "(secrets\.${SECRET}| \${{\ *secrets\.${SECRET}|${SECRET})"; then
        if [[ "$is_workflow" == true ]]; then
          workflow_refs+=("$path")
        else
          case "$kind" in
            json)  json_refs+=("$path");;
            yaml)  yaml_refs+=("$path");;
            properties) props_refs+=("$path");;
          esac
        fi
      fi
      shopt -u nocasematch
    done
  fi

  # escreve resultado deste repo em arquivo próprio
  out="$RESULTS_DIR/${owner}__${name}.tsv"
  printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" \
    "$full" "$srepo" "$svar" "$nadmin" "$truncated" \
    "$(printf '%s|' "${workflow_refs[@]:-}")" \
    "$(printf '%s|' "${json_refs[@]:-}")" \
    "$(printf '%s|' "${yaml_refs[@]:-}")" \
    "$(printf '%s|' "${props_refs[@]:-}")" > "$out"

  # marca progresso
  echo "$full" >> "$DONE_FILE"
}

# ---------- progress monitor ----------
monitor_progress() {
  local total="$1"
  local last=0
  while :; do
    done_now=$(wc -l < "$DONE_FILE" | tr -d ' ')
    (( done_now > total )) && done_now="$total"
    if (( done_now >= total )); then
      logp "[DONE] $done_now/$total repositórios varridos."
      break
    fi
    if (( done_now != last )); then
      logp "[PROGRESS] $done_now/$total…"
      last="$done_now"
    fi
    sleep 0.3
  done
}

# ---------- dispara scans em paralelo ----------
mapfile -t rows < <(jq -r '.[] | [.owner.login,.name,.full_name] | @tsv' <<<"$filtered")
N=${#rows[@]}
if (( N > 0 )); then
  $PROGRESS && monitor_progress "$N" & MON_PID=$! || MON_PID=""
  running=0
  for row in "${rows[@]}"; do
    owner=$(awk '{print $1}' <<<"$row")
    name=$(awk '{print $2}' <<<"$row")
    full=$(awk '{print $3}' <<<"$row")

    # limitar paralelismo
    while (( $(jobs -rp | wc -l) >= WORKERS )); do sleep 0.1; done
    scan_repo "$owner" "$name" "$full" &

  done
  wait
  [[ -n "${MON_PID:-}" ]] && wait "$MON_PID" || true
fi

# ---------- imprime saída no formato solicitado ----------
TMP_RESULTS="$(mktemp)"
cat "$RESULTS_DIR"/*.tsv > "$TMP_RESULTS"

# Campos: full  secret_repo  variable_repo  no_admin  truncated  wf|  json|  yaml|  props|
while IFS=$'\t' read -r full srepo svar nadmin trunc wf jsonf yamlf propsf; do
  found_file_refs=false
  [[ -n "${wf:-}"     && "$wf"     != "|" ]] && found_file_refs=true
  [[ -n "${jsonf:-}"  && "$jsonf"  != "|" ]] && found_file_refs=true
  [[ -n "${yamlf:-}"  && "$yamlf"  != "|" ]] && found_file_refs=true
  [[ -n "${propsf:-}" && "$propsf" != "|" ]] && found_file_refs=true

  if $found_file_refs || [[ "$srepo" == "true" || "$svar" == "true" ]]; then
    tags=()
    [[ "$srepo" == "true" ]] && tags+=("secret_repo")
    [[ "$svar"  == "true" ]] && tags+=("variable_repo")
    [[ -n "${wf:-}"     && "$wf"     != "|" ]] && tags+=("workflow")
    [[ -n "${jsonf:-}"  && "$jsonf"  != "|" ]] && tags+=("json")
    [[ -n "${yamlf:-}"  && "$yamlf"  != "|" ]] && tags+=("yaml")
    [[ -n "${propsf:-}" && "$propsf" != "|" ]] && tags+=("properties")
    echo "$full TEM ($(IFS=,; echo "${tags[*]}"))"
  else
    [[ "$nadmin" == "true" ]] && echo "$full Nao tem permissao"
  fi
done < <(sort -f "$TMP_RESULTS")

# ---------- JSON: somente hits em arquivos ----------
if [[ -n "$SAVE_JSON" ]]; then
  hits="[]"
  while IFS=$'\t' read -r full srepo svar nadmin trunc wf jsonf yamlf propsf; do
    wf_json=$(tr '|' '\n' <<<"${wf:-}"     | sed '/^$/d' | jq -R -s 'split("\n")|map(select(length>0))')
    js_json=$(tr '|' '\n' <<<"${jsonf:-}"  | sed '/^$/d' | jq -R -s 'split("\n")|map(select(length>0))')
    ya_json=$(tr '|' '\n' <<<"${yamlf:-}"  | sed '/^$/d' | jq -R -s 'split("\n")|map(select(length>0))')
    pr_json=$(tr '|' '\n' <<<"${propsf:-}" | sed '/^$/d' | jq -R -s 'split("\n")|map(select(length>0))')
    if [[ "$(jq 'length' <<<"$wf_json")" -gt 0 || "$(jq 'length' <<<"$js_json")" -gt 0 || \
          "$(jq 'length' <<<"$ya_json")" -gt 0 || "$(jq 'length' <<<"$pr_json")" -gt 0 ]]; then
      obj=$(jq -n \
        --arg repo "$full" \
        --argjson wf "$wf_json" \
        --argjson js "$js_json" \
        --argjson ya "$ya_json" \
        --argjson pr "$pr_json" \
        --argjson repo_secret $([[ "$srepo" == "true" ]] && echo true || echo false) \
        --argjson repo_variable $([[ "$svar" == "true" ]] && echo true || echo false) \
        --argjson truncated $([[ "$trunc" == "true" ]] && echo true || echo false) \
        '{
          repo: $repo,
          references: { workflow:$wf, json:$js, yaml:$ya, properties:$pr },
          repo_secret: $repo_secret,
          repo_variable: $repo_variable,
          truncated_tree: $truncated
        }')
      hits=$(jq -c --argjson o "$obj" '. + [$o]' <<<"$hits")
    fi
  done < "$TMP_RESULTS"

  meta=$(jq -n \
    --arg secret "$SECRET" \
    --arg org "$ORG" \
    --arg orgs "$ORG_SECRET_STATUS" \
    --arg orgv "$ORG_VARIABLE_STATUS" \
    --argjson hits "$hits" \
    '{
      secret_or_variable: $secret,
      org: ( $org|length>0
             ? { org:$org, org_secret_status:$orgs, org_variable_status:$orgv }
             : {} ),
      scanned_repos: ($hits|length + 0),
      hits_count: ($hits|length),
      hits: $hits
    }')
  echo "$meta" > "$SAVE_JSON"
fi

# ---------- cleanup ----------
rm -f "$TMP_RESULTS"
rm -rf "$WORKDIR"
