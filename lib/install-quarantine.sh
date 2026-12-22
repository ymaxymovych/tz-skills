#!/usr/bin/env bash
# install-quarantine.sh — 7-денний карантин на нове з відкритих джерел / 7-day quarantine for new open-source releases.
#
#   bash ~/tz-skills/lib/install-quarantine.sh              # Ukrainian
#   KIT_LANG=en bash ~/tz-skills/lib/install-quarantine.sh  # English
#
# Ставить два шари, повторний запуск безпечний / Two layers, safe to re-run:
#   1. правило для Claude у глобальному CLAUDE.md (один раз, з резервною копією)
#   2. механічний замок: npm `min-release-age` і uv `exclude-newer`
#
# ЧОМУ перевіряємо версію npm: до 11.10 npm мовчки ігнорує min-release-age. Налаштування
# тоді є, а захисту немає — саме так і було на комп'ютері автора комплекту до 23.12.2026.
#
# Exit code: 0 — обидва шари працюють; 1 — щось не ввімкнулось (рядки з ✗).

set -u
set -o pipefail

TZ_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KIT_LANG="${KIT_LANG:-uk}"
CLAUDE_MD="$(dirname "${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}")/CLAUDE.md"
NPM_PIN="11.21.3"   # опубліковано 2026-11-18; потребує Node 20.17+ або 22.9+
RC=0

L() { if [ "$KIT_LANG" = "en" ]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }
ok()  { printf '✓ %s\n' "$1"; }
bad() { printf '✗ %s\n' "$1"; RC=1; }

# ── 1. Правило для Claude ─────────────────────────────────────────────────────
if [ "$KIT_LANG" = "en" ]; then BLOCK="$TZ_ROOT/docs/QUARANTINE_CLAUDE_BLOCK.en.md"; else BLOCK="$TZ_ROOT/docs/QUARANTINE_CLAUDE_BLOCK.md"; fi
if [ -f "$CLAUDE_MD" ] && grep -q 'quarantine-7d:begin' "$CLAUDE_MD"; then
  ok "$(L 'правило карантину вже є у' 'quarantine rule already in') $CLAUDE_MD"
else
  mkdir -p "$(dirname "$CLAUDE_MD")"
  BACKUP="$CLAUDE_MD.bak-$(date +%Y%m%d)"
  if [ -f "$CLAUDE_MD" ] && [ ! -f "$BACKUP" ]; then cp "$CLAUDE_MD" "$BACKUP"; fi
  if { printf '\n'; cat "$BLOCK"; } >> "$CLAUDE_MD"; then
    ok "$(L 'правило карантину дописано у' 'quarantine rule added to') $CLAUDE_MD"
  else
    bad "$(L 'не вдалося дописати правило у' 'could not add the rule to') $CLAUDE_MD"
  fi
fi

# ── 2. npm ────────────────────────────────────────────────────────────────────
npm_supports_age() { # 11.10+
  local v major minor
  v="$(npm --version 2>/dev/null | tr -d '\r')"; major="${v%%.*}"; minor="${v#*.}"; minor="${minor%%.*}"
  [ "${major:-0}" -gt 11 ] 2>/dev/null || { [ "${major:-0}" -eq 11 ] && [ "${minor:-0}" -ge 10 ]; } 2>/dev/null
}
if command -v npm >/dev/null 2>&1; then
  if ! npm_supports_age; then
    npm install -g "npm@$NPM_PIN" --no-audit --no-fund >/dev/null 2>&1
    hash -r
  fi
  if npm_supports_age; then
    age="$(npm config get min-release-age 2>/dev/null | tr -d '\r')"
    if ! [ "$age" -ge 7 ] 2>/dev/null; then
      npm config set min-release-age 7 --location=user
      age="$(npm config get min-release-age 2>/dev/null | tr -d '\r')"
    fi
    if [ "$age" -ge 7 ] 2>/dev/null; then ok "npm $(npm --version): $(L 'версії, молодші за' 'versions younger than') $age $(L 'дн., не ставляться' 'days are refused')"
    else bad "$(L 'npm: min-release-age не записався' 'npm: min-release-age was not saved')"; fi
  else
    bad "npm $(npm --version 2>/dev/null): $(L "заστарий для карантину, оновити не вдалося. Claude: npm install -g npm@$NPM_PIN і запусти скрипт ще раз" "too old for the quarantine and could not be updated. Claude: npm install -g npm@$NPM_PIN, then run this script again")"
  fi
else
  ok "$(L 'npm не встановлено — замикати нічого; після встановлення Node запусти скрипт ще раз' 'npm is not installed — nothing to lock; run this script again after installing Node')"
fi

# ── 3. uv (Python) ────────────────────────────────────────────────────────────
if command -v uv >/dev/null 2>&1; then
  # На Windows uv читає %APPDATA%\uv\uv.toml, а не ~/.config/uv/uv.toml.
  if [ -n "${APPDATA:-}" ]; then UV_DIR="$(cygpath -u "$APPDATA" 2>/dev/null || printf '%s' "$APPDATA")/uv"; else UV_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/uv"; fi
  UV_TOML="$UV_DIR/uv.toml"
  # Лише секція [pip]: загальний exclude-newer змусив би `uv run` переписувати uv.lock у чужих проєктах
  # (перевірено на telegram-mcp). Для uvx і `uv add` діє правило в CLAUDE.md.
  if [ -f "$UV_TOML" ] && sed -n '/^[[:space:]]*\[pip\]/,/^[[:space:]]*\[[^p]/p' "$UV_TOML" | grep -q '^[[:space:]]*exclude-newer'; then
    ok "uv: $(L 'карантин уже ввімкнено' 'quarantine already on') ($UV_TOML)"
  else
    mkdir -p "$UV_DIR"
    if [ -f "$UV_TOML" ]; then cp "$UV_TOML" "$UV_TOML.bak-$(date +%Y%m%d)"; fi
    if [ -f "$UV_TOML" ] && grep -q '^[[:space:]]*\[pip\]' "$UV_TOML"; then
      TMP="$(sed 's/^[[:space:]]*\[pip\].*/&\nexclude-newer = "7 days"/' "$UV_TOML")" && printf '%s\n' "$TMP" > "$UV_TOML"
    else
      printf '\n[pip]\nexclude-newer = "7 days"\n' >> "$UV_TOML"
    fi
    if uv pip compile - </dev/null >/dev/null 2>&1; then ok "uv pip: $(L 'версії, молодші за 7 дн., не ставляться' 'versions younger than 7 days are refused')"
    else bad "$(L 'uv: налаштування не прийнято. Claude: онови uv і перевір' 'uv: the setting was rejected. Claude: update uv and check') $UV_TOML"; fi
  fi
fi

exit "$RC"
