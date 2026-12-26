#!/usr/bin/env bash
# Звіряє встановлені скіли з каноном у цьому репо. Різницю CRLF/LF і зайві локальні файли не рахує.
# У tz-review і tz-verify звіряється лише SKILL.md: допоміжні скрипти там можуть бути налаштовані під власника.

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)" || exit 2
installed_dir="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
status=0

for skill in tz-go tz-draft tz-review tz-verify rozbir karta business-go; do
    if [[ ! -f "$repo_dir/skills/$skill/SKILL.md" ]]; then
        printf 'Немає канонічного файла: %s\n' "$repo_dir/skills/$skill/SKILL.md" >&2
        status=1
        continue
    fi
    case "$skill" in
        tz-review|tz-verify) files="$skill/SKILL.md" ;;
        *) files="$(cd "$repo_dir/skills" && find "$skill" -type f)" ;;
    esac
    same=1
    while IFS= read -r path; do
        if [[ ! -f "$installed_dir/$path" ]]; then
            printf '%s → немає копії\n' "$path"
        elif cmp -s <(tr -d '\r' < "$repo_dir/skills/$path") <(tr -d '\r' < "$installed_dir/$path"); then
            continue
        else
            printf '%s → РІЗНИЙ\n' "$path"
        fi
        same=0
        status=1
    done <<< "$files"
    if (( same )); then printf '%s → однаковий\n' "$skill"; fi
done

exit "$status"
