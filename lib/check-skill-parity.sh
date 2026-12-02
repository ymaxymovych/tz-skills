#!/usr/bin/env bash

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)" || exit 2
installed_dir="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
status=0

for skill in tz-go tz-draft tz-review tz-verify; do
    canonical="$repo_dir/skills/$skill/SKILL.md"
    installed="$installed_dir/$skill/SKILL.md"
    if [[ ! -f "$canonical" ]]; then
        printf '%s → РІЗНИЙ\n' "$skill"
        printf 'Немає канонічного файла: %s\n' "$canonical" >&2
        status=1
    elif [[ ! -f "$installed" ]]; then
        printf '%s → немає копії\n' "$skill"
    elif cmp -s -- "$canonical" "$installed"; then
        printf '%s → однаковий\n' "$skill"
    else
        printf '%s → РІЗНИЙ\n' "$skill"
        status=1
    fi
done

exit "$status"
