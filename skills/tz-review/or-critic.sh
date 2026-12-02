#!/usr/bin/env bash
# Критик OpenRouter для /tz-review. Ключ береться зі змінної середовища OPENROUTER_API_KEY.
set -euo pipefail
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then echo 'usage: or-critic.sh <prompt_file> <out_file> <high|low>' >&2; exit 1; fi
python_bin=python
command -v "$python_bin" >/dev/null || python_bin=python3
"$python_bin" - "$@" <<'PY'
import json, os, pathlib, re, sys, time, urllib.request, urllib.error

def main():
    prompt_path, output = map(pathlib.Path, sys.argv[1:3])
    effort = sys.argv[3] if len(sys.argv) > 3 else 'high'
    if effort not in ('high', 'low'):
        raise ValueError('effort must be high or low')
    if prompt_path.resolve() == output.resolve():
        raise ValueError('prompt and output must differ')
    prompt = prompt_path.read_text(encoding='utf-8-sig')
    key = os.environ.get('OPENROUTER_API_KEY', '').strip()
    if not key:
        raise ValueError('missing OpenRouter key')
    meta_path = pathlib.Path(str(output)+'.meta.json')
    if output.exists() or meta_path.exists():
        raise ValueError("choose a new output path for each run")
    requested = os.environ.get('OR_CRITIC_MODEL', 'deepseek/deepseek-v4.1')
    model = requested
    # Перевіряємо каталог, бо доступність моделі може змінитися.
    if requested == 'deepseek/deepseek-v4.1':
        with urllib.request.urlopen('https://openrouter.ai/api/v1/models', timeout=30) as r:
            ids = {m['id'] for m in json.load(r)['data']}
        if requested not in ids and 'deepseek/deepseek-v4.1-flash' in ids:
            model = 'deepseek/deepseek-v4.1-flash'
            print('or-critic: catalog alias '+requested+' -> '+model, file=sys.stderr)
    output.parent.mkdir(parents=True, exist_ok=True)
    attempts = []
    for attempt in (1, 2):
        selected = model if attempt == 1 else os.environ.get('OR_CRITIC_FALLBACK_MODEL', 'z-ai/glm-5.3')
        body = {'model':selected,'messages':[{'role':'user','content':prompt}],
                'max_tokens':16000,'reasoning':{'enabled':True,'effort':effort},'usage':{'include':True}}
        req = urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',data=json.dumps(body).encode(),
            headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=900) as response:
                result = json.load(response)
            if result.get('error'):
                raise ValueError('API error response')
            text = result['choices'][0]['message'].get('content')
            finish = result['choices'][0].get('finish_reason')
            usage = result.get('usage', {})
            attempts.append({'attempt':attempt,'model':result.get('model', selected),'usage':usage,'finish_reason':finish})
            meta_path.write_text(json.dumps({'requested_model':requested,'effort':effort,'attempts':attempts},indent=2),encoding='utf-8')
            if not isinstance(text,str) or not text.strip() or not re.search(r'^VERDICT: (?:ship-as-is|minor fixes|major rework|reject|CLEAR|BLOCKERS)[ \t]*$', text, re.MULTILINE):
                raise ValueError('reply has no VERDICT')
            if finish != 'stop':
                raise ValueError('incomplete response')
            temp = pathlib.Path(str(output)+'.tmp')
            temp.write_text(text,encoding='utf-8'); temp.replace(output)
            print('or-critic ok: model='+str(result.get('model',selected))+' effort='+effort+' chars='+str(len(text))+' cost_usd='+str(usage.get('cost')))
            return
        except urllib.error.HTTPError as e:
            # Do not print API bodies: they may echo sensitive request data.
            reason = 'HTTP '+str(e.code)
            fatal = e.code in (401,402,403)
        except (ValueError, KeyError, IndexError, TypeError, OSError) as e:
            reason = str(e) if isinstance(e,ValueError) else type(e).__name__
            fatal = False
        print('or-critic: attempt '+str(attempt)+'/2 failed: '+reason, file=sys.stderr)
        if fatal or attempt == 2:
            raise ValueError('critic failed; no valid output written')
        time.sleep(2)

try:
    main()
except Exception as e:
    print('or-critic failed: '+(str(e) if isinstance(e,ValueError) else type(e).__name__),file=sys.stderr)
    sys.exit(1)
PY
