#!/usr/bin/env bash
# Критик NIM для /tz-review.
# Запуск: nim-critic.sh <prompt_file> <out_file> [low|high]
# Ключ береться зі змінної середовища NVIDIA_API_KEY.
set -euo pipefail
PROMPT="${1:?prompt file}"; OUT="${2:?out file}"; EFFORT="${3:-high}"
MODEL="${NIM_CRITIC_MODEL:-nvidia/nemotron-3.5-super-vl-120b-a12b}"
: "${NVIDIA_API_KEY:?set NVIDIA_API_KEY in the environment}"
case "$EFFORT" in high|low) ;; *) echo "effort must be high or low" >&2; exit 1 ;; esac
export NVIDIA_API_KEY MODEL EFFORT
python_bin=python
command -v "$python_bin" >/dev/null || python_bin=python3
"$python_bin" - "$PROMPT" "$OUT" <<'EOF'
import sys, os, json, re, urllib.request
from pathlib import Path
if Path(sys.argv[2]).exists():
    sys.exit("nim-critic: choose a new output path for each run")
prompt = open(sys.argv[1], encoding="utf-8").read()
prompt += ("\nRepeat the requested VERDICT line at the very end of your reply.")
think = os.environ["EFFORT"] == "high"
body = {"model": os.environ["MODEL"], "max_tokens": 8000, "temperature": 0.2,
        "messages": [{"role": "user", "content": prompt}],
        "chat_template_kwargs": {"enable_thinking": think}}
req = urllib.request.Request("https://integrate.api.nvidia.com/v1/chat/completions",
      data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + os.environ["NVIDIA_API_KEY"],
      "Content-Type": "application/json"})
import time, urllib.error
for attempt in range(1, 4):  # Тимчасові помилки сервісу.
    try:
        r = json.load(urllib.request.urlopen(req, timeout=900)); break
    except urllib.error.HTTPError as e:
        if e.code in (429, 500, 502, 503, 504) and attempt < 3:
            print(f"nim-critic: HTTP {e.code}, retry {attempt}/3 in {15*attempt}s", file=sys.stderr)
            time.sleep(15 * attempt); continue
        raise
choice = r["choices"][0]
if choice.get("finish_reason") != "stop":
    sys.exit("nim-critic: incomplete reply (finish_reason=" + str(choice.get("finish_reason")) + ")")
text = choice["message"]["content"]
verdict = re.search(
        r"(?:\A|\n)VERDICT: (?:ship-as-is|minor fixes|major rework|reject|CLEAR|BLOCKERS)[ \t]*\n?\Z",
        text) if isinstance(text, str) else None
if verdict is None:
    sys.exit("nim-critic: reply has no final allowed VERDICT - treating as failed run")
Path(sys.argv[2]).open("x", encoding="utf-8").write(text)
print(f"nim-critic ok: model={os.environ['MODEL']} thinking={think} chars={len(text)}")
EOF
