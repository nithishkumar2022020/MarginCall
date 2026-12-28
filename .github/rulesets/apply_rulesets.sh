#!/usr/bin/env bash
set -euo pipefail

REPO="${GITHUB_REPO:-nithishkumar2022020/MarginCall}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

RULESET_FILES=(
  "${SCRIPT_DIR}/main-branch-protection.json"
  "${SCRIPT_DIR}/develop-branch-protection.json"
  "${SCRIPT_DIR}/checkpoint-tags-immutability.json"
)

existing_json="$(gh api "repos/${REPO}/rulesets")"

for ruleset_file in "${RULESET_FILES[@]}"; do
  ruleset_name="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["name"])' "${ruleset_file}")"
  existing_id="$(python3 -c '
import json, sys
items = json.loads(sys.argv[1])
target = sys.argv[2]
for item in items:
    if item.get("name") == target:
        print(item["id"])
        break
' "${existing_json}" "${ruleset_name}")"

  if [[ -n "${existing_id}" ]]; then
    echo "Updating existing ruleset '${ruleset_name}' (id=${existing_id}) on ${REPO}..."
    gh api --method PUT "repos/${REPO}/rulesets/${existing_id}" --input "${ruleset_file}" > /dev/null
  else
    echo "Creating ruleset '${ruleset_name}' on ${REPO}..."
    gh api --method POST "repos/${REPO}/rulesets" --input "${ruleset_file}" > /dev/null
  fi
done

echo "Active rulesets on ${REPO}:"
gh api "repos/${REPO}/rulesets" --jq '.[] | {id: .id, name: .name, target: .target, enforcement: .enforcement}'
