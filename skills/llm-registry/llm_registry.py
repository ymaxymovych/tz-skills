#!/usr/bin/env python3
"""Local catalog and chat probes for NVIDIA NIM and free OpenRouter models."""

import argparse
import base64
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASES = {
    "nim": "https://integrate.api.nvidia.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
KEY_NAMES = {"nim": "NVIDIA_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
RPM = {"nim": 40, "openrouter": 20}
MAX_MODELS = 60  # per provider, per run
SLOW_MS = 15_000
FRESH_FOR = timedelta(days=3)
MODEL_ID = re.compile(r"~?[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+(?::[a-zA-Z0-9_.-]+)?")
NON_CHAT = re.compile(
    r"embed|rerank|guard|vision|audio|tts|ocr|safety|omni|nvclip|"
    r"(?:^|[-./])(?:vl|vlm|clip|translate|calibration|detector|pii|image|video)(?:[-./:]|$)",
    re.I,
)
KEY_LINE = re.compile(
    r"""^\s*(?:export\s+)?(NVIDIA_API_KEY|OPENROUTER_API_KEY)\s*=\s*"""
    r"""(['"]?)([a-zA-Z0-9_.-]+)\2(?:\s+#.*|\s*)$"""
)
UA_PROMPT = "Відповідай одним реченням українською: чому листя восени жовтіє?"
TASK_NAME = "TZSkillsLLMRegistry"
CRON_MARKER = "# tz-skills llm-registry"


class ProbeUnavailable(Exception):
    """A quota, account or network issue prevented measuring the model."""


class RegistryError(Exception):
    """An error with a safe explanation for students."""


def home_dir():
    return Path(os.environ.get("HOME") or Path.home())


def credentials():
    """Read only supported assignments. The file is never executed."""
    path = home_dir() / ".tz-skills.env"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        text = ""
    keys = {}
    for line in text.splitlines():
        if match := KEY_LINE.fullmatch(line):
            keys[match[1]] = match[3]
    return path, text, keys


def write_atomic(path, content):
    file = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
    )
    temporary = Path(file.name)
    try:
        with file:
            file.write(content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def http_json(url, body=None, key=None, timeout=30):
    headers = {"Accept": "application/json", "User-Agent": "tz-skills/llm-registry"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(url, data=data, headers=headers)
    if key:
        request.add_unredirected_header("Authorization", "Bearer " + key)
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def fetch_catalog(provider):
    payload = http_json(BASES[provider] + "/models")
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows
    ):
        raise ValueError("catalog data is invalid")
    return rows


def is_free(row):
    pricing = row.get("pricing") or {}
    try:
        return (
            Decimal(str(pricing["prompt"])) == Decimal(str(pricing["completion"])) == 0
            and all(Decimal(str(value)) == 0 for value in pricing.values() if value is not None)
        )
    except (InvalidOperation, KeyError, TypeError, AttributeError):
        return False


def is_chat(row):
    model = row["id"]
    if not MODEL_ID.fullmatch(model) or NON_CHAT.search(model):
        return False
    if model in {"openrouter/free", "openrouter/auto"}:
        return False
    if NON_CHAT.search(str(row.get("model_type") or "")):
        return False
    arch = row.get("architecture") or {}
    inputs = arch.get("input_modalities")
    outputs = arch.get("output_modalities")
    if (inputs and "text" not in inputs) or (outputs and "text" not in outputs):
        return False
    source, _, target = (arch.get("modality") or "").partition("->")
    if target and ("text" not in source.split("+") or "text" not in target.split("+")):
        return False
    endpoints = row.get("endpoints") or []
    return not endpoints or any(endpoint.endswith("/chat/completions") for endpoint in endpoints)


def benchmark(row):
    aa = ((row.get("benchmarks") or {}).get("artificial_analysis") or {})
    return {
        "aa_intelligence": aa.get("intelligence_index"),
        "aa_coding": aa.get("coding_index"),
    }


def benchmark_id(model):
    return model[:-5] if model.endswith(":free") else model


def score(value):
    return value if type(value) in (int, float) and math.isfinite(value) else -math.inf


def rank(rows, index="aa_intelligence"):
    return sorted(rows, key=lambda row: (
        -score(row.get(index)),
        row["latency_ms"] if row.get("latency_ms") is not None else math.inf,
        row["id"],
    ))


def fresh(timestamp, now):
    try:
        age = now - datetime.fromisoformat(timestamp)
    except (TypeError, ValueError):
        return False
    return timedelta(0) <= age < FRESH_FOR


def available(row, now):
    expiry = row.get("expiration_date")
    return (
        row["status"] in {"ok", "slow"} and fresh(row.get("last_ok"), now)
        and (not expiry or not isinstance(expiry, str) or expiry[:10] > now.date().isoformat())
    )


def ranked_nim(registry, now):
    return rank([
        row for row in registry["models"] if row["provider"] == "nim"
        and MODEL_ID.fullmatch(row["id"]) and available(row, now)
    ])


def nim_pair(registry, now):
    rows = ranked_nim(registry, now)
    if rows:
        first = rows[0]["id"]
        vendor = first.split("/")[0].lower()
        for row in rows[1:]:
            if row["id"].split("/")[0].lower() != vendor:
                return first, row["id"]
    return ()


class Pacer:
    def __init__(self, rpm):
        self.interval = 60 / rpm + 0.01
        self.next_start = 0

    def wait(self):
        delay = self.next_start - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.next_start = time.monotonic() + self.interval


def probe(provider, row, key, pacer, ua=False):
    """Return (latency in ms, content), or (None, "") after two failed tries."""
    body = {
        "model": row["id"],
        "messages": [{"role": "user", "content": UA_PROMPT if ua else "Reply with one word: OK"}],
        "max_tokens": 64 if ua else 16,
    }
    if provider == "nim":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    elif (row.get("reasoning") or {}).get("mandatory"):
        body["max_tokens"] = 256
    else:
        body["reasoning"] = {"enabled": False}
    quota_limited = False
    for _ in range(2):
        pacer.wait()
        start = time.monotonic()
        try:
            response = http_json(BASES[provider] + "/chat/completions", body, key, timeout=40)
            choice = response["choices"][0]
            content = choice["message"].get("content")
            if isinstance(content, str) and content.strip():
                return round((time.monotonic() - start) * 1000), content
            if choice.get("finish_reason") == "length":
                # Reasoning may be mandatory or the server may ignore the off switch.
                body["max_tokens"] = 256
        except HTTPError as error:
            if error.code in (401, 402):
                raise ProbeUnavailable(f"HTTP {error.code}") from None
            quota_limited = quota_limited or error.code == 429
            if error.code in (400, 422):
                # Some chat templates reject extra parameters.
                body.pop("chat_template_kwargs", None)
                body.pop("reasoning", None)
        except URLError as error:
            if not isinstance(error.reason, TimeoutError):
                raise ProbeUnavailable("мережа недоступна") from None
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass
    if quota_limited:
        raise ProbeUnavailable("HTTP 429")
    return None, ""


def cyrillic_share(content):
    letters = [letter for letter in content if letter.isalpha()]
    return sum("\u0400" <= letter <= "\u04ff" for letter in letters) / len(letters) if letters else 0


def scan_provider(provider, catalog, key, models, benchmarks, now, limit, ua):
    eligible = {
        row["id"]: row for row in catalog if is_chat(row)
        and (provider == "nim" or is_free(row))
    }
    # A successful catalog read proves removal even if probing is disabled or capped.
    for (source, model), old in list(models.items()):
        if source == provider and model not in eligible:
            models[source, model] = dict(old, status="dead", latency_ms=None, ua_ok=None)

    if not key:
        return f"немає ключа для перевірки ({len(eligible)} у каталозі)"

    # Give previously untested or least recently tested models a turn after hitting the cap.
    ordered = sorted(eligible, key=lambda model: (
        models.get((provider, model), {}).get("checked_at", ""), model,
    ))
    pacer = Pacer(RPM[provider])
    stamp = now.isoformat()
    for model in ordered[:limit]:
        row = eligible[model]
        old = models.get((provider, model), {})
        latency, _ = probe(provider, row, key, pacer)
        ua_ok = None
        ua_error = None
        if ua and latency is not None:
            try:
                _, content = probe(provider, row, key, pacer, ua=True)
                ua_ok = cyrillic_share(content) >= 0.6
            except ProbeUnavailable as error:
                ua_error = error
        aa = benchmarks.get(benchmark_id(model), {})
        models[provider, model] = {
            "provider": provider, "id": model,
            "status": "dead" if latency is None else "slow" if latency > SLOW_MS else "ok",
            "latency_ms": latency, "ua_ok": ua_ok,
            "aa_intelligence": aa.get("aa_intelligence"), "aa_coding": aa.get("aa_coding"),
            "first_seen": old.get("first_seen", stamp),
            "last_ok": old.get("last_ok") if latency is None else stamp,
            "checked_at": stamp, "expiration_date": row.get("expiration_date"),
        }
        if ua_error:
            raise ua_error
    return f"перевірено {min(limit, len(ordered))} із {len(ordered)}"


def changes(previous, current):
    diff = []
    for key, row in sorted(current.items()):
        old = previous.get(key)
        label = None
        if old is None:
            label = "new"
        elif old["status"] != "dead" and row["status"] == "dead":
            label = "died"
        elif old["status"] == "dead" and row["status"] != "dead":
            label = "revived"
        if label:
            diff.append(f"{label} {key[0]}/{key[1]}")
    return diff


def report(models, states, now):
    lines = ["# Безкоштовні моделі", "", f"Оновлено {now:%Y-%m-%d %H:%M} UTC.", ""]
    categories = [
        ("Для критиків", "aa_intelligence", False),
        ("Для коду", "aa_coding", False),
        ("Для української", "aa_intelligence", True),
    ]
    for provider, name in (("nim", "NVIDIA NIM"), ("openrouter", "OpenRouter")):
        lines.extend([f"## {name}", "", states[provider], ""])
        live = [row for row in models if row["provider"] == provider and available(row, now)]
        for title, index, needs_ua in categories:
            lines.extend([f"### {title}", ""])
            leaders = rank([row for row in live if not needs_ua or row["ua_ok"]], index)[:5]
            if not leaders:
                lines.append("Поки немає підтверджених моделей.")
            for row in leaders:
                rating = row.get(index)
                aa = f", AA {rating}" if rating is not None else ""
                lines.append(f"- `{row['id']}` · {row['latency_ms']} мс{aa}")
            lines.append("")
    return "\n".join(lines)


def read_registry(path):
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
        rows = registry["models"]
        if not isinstance(rows, list) or any(
            row["provider"] not in BASES or not MODEL_ID.fullmatch(row["id"])
            or row["status"] not in {"ok", "slow", "dead"} for row in rows
        ):
            raise ValueError("invalid models")
        return registry
    except FileNotFoundError:
        return {"models": []}
    except (KeyError, TypeError, ValueError):
        print("Не вдалося прочитати попередній реєстр.", file=sys.stderr)
        return {"models": []}


def error_label(error):
    if isinstance(error, HTTPError):
        return f"HTTP {error.code}"
    return type(error).__name__


def scan(args, path):
    catalogs = {}
    states = {}
    for provider in BASES:
        try:
            catalogs[provider] = fetch_catalog(provider)
        except (OSError, ValueError) as error:
            states[provider] = f"каталог недоступний ({error_label(error)})"
            print(f"{provider}: {states[provider]}", file=sys.stderr)
    if not catalogs:
        return 1

    if args.dry_run:
        for provider, rows in catalogs.items():
            eligible = [row for row in rows if is_chat(row)
                        and (provider == "nim" or is_free(row))]
            print(f"{provider}: {len(eligible)} моделей у каталозі")
            for row in eligible[:args.limit]:
                print("  " + row["id"])
        return 0

    _, _, saved = credentials()
    keys = {provider: os.environ.get(name) or saved.get(name) for provider, name in KEY_NAMES.items()}
    if not any(keys.values()):
        print("Додай NVIDIA_API_KEY або OPENROUTER_API_KEY у ~/.tz-skills.env.", file=sys.stderr)
        return 2

    previous = {(row["provider"], row["id"]): row for row in read_registry(path)["models"]}
    current = previous.copy()
    now = datetime.now(timezone.utc)
    aa_by_id = {}
    for row in catalogs.get("openrouter", []):
        model = benchmark_id(row["id"])
        aa = {field: value for field, value in benchmark(row).items() if value is not None}
        if aa:
            aa_by_id.setdefault(model, {}).update(aa)

    scanned = False
    for provider, rows in catalogs.items():
        try:
            states[provider] = scan_provider(
                provider, rows, keys[provider], current, aa_by_id, now, args.limit, args.ua
            )
        except ProbeUnavailable as error:
            states[provider] = f"проби призупинено ({error})"
        else:
            scanned = scanned or bool(keys[provider])
        print(f"{provider}: {states[provider]}", file=sys.stderr)
    models = [row for _, row in sorted(current.items())]
    write_atomic(path, json.dumps({
        "updated_at": now.isoformat(), "providers": states, "models": models,
    }, ensure_ascii=False, indent=2) + "\n")
    write_atomic(path.with_suffix(".md"), report(models, states, now))
    for change in changes(previous, current):
        print(change)
    return 0 if scanned else 2


@contextmanager
def scan_lock(path):
    """The OS releases the lock if the process is interrupted."""
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def persist_keys():
    path, content, saved = credentials()
    updates = {name: os.environ[name] for name in KEY_NAMES.values()
               if os.environ.get(name) and os.environ[name] != saved.get(name)}
    if not (updates or saved):
        raise RegistryError("Додай ключ у ~/.tz-skills.env перед встановленням.")
    if any(not re.fullmatch(r"[a-zA-Z0-9_.-]+", value) for value in updates.values()):
        raise RegistryError("Перевір формат ключів API в оточенні.")
    if updates:
        lines = [line for line in content.splitlines()
                 if not ((match := KEY_LINE.fullmatch(line)) and match[1] in updates)]
        lines.extend(f"{name}={value}" for name, value in updates.items())
        write_atomic(path, "\n".join(lines) + "\n")


def windows_schedule(install):
    env = dict(os.environ, TZ_REGISTRY_TASK=TASK_NAME)
    script = r"""
$ErrorActionPreference = 'Stop'
"""
    if install:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        env.update(
            TZ_REGISTRY_PYTHON=str(pythonw if pythonw.is_file() else sys.executable),
            TZ_REGISTRY_SCRIPT=str(Path(__file__).resolve()),
        )
        script += r"""
$action = New-ScheduledTaskAction -Execute $env:TZ_REGISTRY_PYTHON -Argument ('-X utf8 "' + $env:TZ_REGISTRY_SCRIPT + '" --scheduled')
$trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(8))
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $env:TZ_REGISTRY_TASK -TaskPath '\' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Get-ScheduledTask -TaskName $env:TZ_REGISTRY_TASK -TaskPath '\' | Out-Null
"""
    else:
        script += r"""
$task = Get-ScheduledTask -TaskName $env:TZ_REGISTRY_TASK -TaskPath '\' -ErrorAction SilentlyContinue
if ($task) { $task | Unregister-ScheduledTask -Confirm:$false }
"""
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
         base64.b64encode(script.encode("utf-16-le")).decode("ascii")],
        env=env, check=True,
    )


def cron_schedule(install):
    env = dict(os.environ, LC_ALL="C")
    result = subprocess.run(
        ["crontab", "-l"], env=env, capture_output=True, encoding="utf-8",
    )
    if result.returncode and "no crontab for" not in result.stderr.lower():
        raise RegistryError("Не вдалося прочитати crontab.")
    lines = [line for line in result.stdout.splitlines()
             if not line.endswith(" " + CRON_MARKER)]
    if install:
        command = " ".join(shlex.quote(arg) for arg in (
            sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--scheduled",
        ))
        command = command.replace("%", r"\%")
        lines.append(f"0 8 * * * {command} {CRON_MARKER}")
    content = "\n".join(lines) + "\n" if lines else ""
    if content != result.stdout:
        subprocess.run(["crontab", "-"], input=content, encoding="utf-8", check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="list candidates without keys or writes")
    mode.add_argument("--install", action="store_true", help="install the daily scan at 08:00")
    mode.add_argument("--uninstall", action="store_true", help="remove the daily scan")
    mode.add_argument("--nim-pair", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--nim-top", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--limit", type=int, default=MAX_MODELS, help="models per provider (1–60)")
    parser.add_argument("--ua", action="store_true", help="also probe for Ukrainian")
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= MAX_MODELS:
        parser.error("--limit must be 1–60")

    path = home_dir() / ".tz-skills" / "llm-registry.json"
    try:
        if args.nim_pair or args.nim_top:
            if not path.is_file() or time.time() - path.stat().st_mtime >= FRESH_FOR.total_seconds():
                return 1
            data = read_registry(path)
            now = datetime.now(timezone.utc)
            models = nim_pair(data, now) if args.nim_pair else [
                row["id"] for row in ranked_nim(data, now)[:1]
            ]
            if not models:
                return 1
            sys.stdout.buffer.write(("\n".join(models) + "\n").encode("ascii"))
            return 0
        if args.install or args.uninstall:
            if args.install:
                persist_keys()
            (windows_schedule if os.name == "nt" else cron_schedule)(args.install)
            print("Розклад встановлено на 08:00." if args.install else "Розклад видалено.")
            return 0
        if args.dry_run:
            return scan(args, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with scan_lock(path.with_suffix(".lock")):
            if args.scheduled:
                args.ua = True
                with path.with_suffix(".log").open("w", encoding="utf-8") as log:
                    with redirect_stdout(log), redirect_stderr(log):
                        print(datetime.now(timezone.utc).isoformat())
                        return scan(args, path)
            return scan(args, path)
    except (OSError, ValueError, subprocess.CalledProcessError, RegistryError) as error:
        detail = str(error) if isinstance(error, RegistryError) else error_label(error)
        print(f"Помилка реєстру: {detail}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
