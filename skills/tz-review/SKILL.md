---
name: tz-review
description: Cross-review a TZ, architecture decision, or risky change through 3 independent LLM critics (any mix of Claude/Codex/Gemini CLIs, OpenRouter, or NVIDIA NIM) with a fixed 12-category checklist (0-11, starting with Job-to-be-Done & success criteria), 3 iterations, grounding loops, and orchestrator-driven synthesis. Invoke when the user has a major TZ ready for review or is choosing between significant technical approaches. Works in whatever language the user writes in (Ukrainian, English, any other).
allowed-tools: Bash, Read, Write, Edit, Glob, Grep
---

# TZ Cross-Review Protocol

Evidence-based multi-LLM review for specs, architecture decisions, and high-stakes PRs. Design grounded in 2026 multi-agent research: checklist-driven prompts (≈+16pp coverage vs free-form), independent parallel critique (no debate → avoids groupthink and hallucination cascades), stateless reviewers + orchestrator-curated changelogs (hybrid against both anchoring bias and coherence loss), grounding loops (post-review Perplexity verification of factual claims), citation requirement (findings cite TZ sections so hallucinated findings are detectable).

## Language

Work in the language the user writes or dictates in. Detect it from the dictation, the
draft, or the first message; if it is mixed or unclear, do not ask — use English.
Everything user-facing follows that language: the TZ document, the questions and their
recommended answers, the review journal, progress lines, the final report, and any commit
messages you write on the user's behalf. Keep verbatim: command names (`/tz-go`), file
names, code, config keys, and the code words — «ФІНІШ», "FINISH" and "DONE" are the SAME
code word in any language. The Ukrainian text blocks inside this skill are templates of
MEANING, not strings to paste: render them faithfully in the user's language. Prompts sent
to critic models may stay in English (models handle it best), but every finding you quote
back to the user is translated. Never switch language mid-run because a source file or a
kit template happens to be in another language.


## Knowledge-base grounding (added 2026-09-24; tightened after the coordinator's independent eval)

**Detection (bounded).** ROOT = `git rev-parse --show-toplevel` of the folder that holds the TZ (or of the repo under review). Look for `KNOWLEDGE_BASE.md` ONLY from the TZ's folder up to ROOT, never above ROOT (a stray marker in a parent folder like `C:\Projects\` must not switch this on for other projects; a worktree nested inside the main checkout stops at its own ROOT). A marker may be a pointer: a line `kb: <path to another KNOWLEDGE_BASE.md>` — follow it once. No marker within ROOT → skip this section entirely. Wikis, call notes or digests without a marker are ordinary context, not a knowledge base.

**Smoke test before use (mandatory).** Run the marker's search command once with the known query given in the marker. If it fails, returns nothing, or silently falls back to a weaker mode (e.g. keyword-only) → report «KB grounding degraded» and do NOT claim «no contradictions found».

**Rules when active.**
1. RAW evidence returned by the search command is the source of truth; wiki pages and summaries are navigation only.
2. Every claim about history, past failures, user pain or the rationale of a requirement cites evidence ids with their tier.
3. Critics/verifiers get the search command in their prompt and check each requirement of their module against the KB, looking for contradicting evidence.
4. Tiers come from the marker; default mapping: A = code/config at HEAD, ADR/DECISIONS files, the owner's verbatim dated rules (CLAUDE.md, memory, owner-decision files); B = done card / merged PR; C = chat, draft; D = LLM summary / wiki without raw evidence; E = no source.
5. Newer evidence supersedes older: judge severity on the strongest evidence that has NO newer evidence contradicting it.
6. Severity: A/B → high; C → medium, phrased «історичний контекст, перевірити»; D/E → not a finding, at most a question.
7. Report how many requirements were checked against the KB, the smoke-test result, and what changed because of it.

## Critic providers (portable — configure once)

The three "critics" are NOT hard-wired to specific CLIs. They are three **slots** — `critic_a`, `critic_b`, `critic_c` — each routed by `providers.json` to any backend: a local CLI (`claude-cli` / `codex-cli` / `gemini-cli`), **OpenRouter**, or **NVIDIA NIM** (free hosted models). The only hard rule: the three slots MUST use **different model vendors** — that is what makes the review a cross-check instead of an echo.

All critic calls in the portable path go through the dispatcher. Resolve an absolute path to the pack at Step 0. The clone remains available when `SKILL.md` is read from the installed skills directory.

```bash
LLM="${TZ_LLM_CRITIC:-$HOME/tz-skills/lib/llm-critic.sh}"   # set override for another clone location
bash "$LLM" --list           # show configured slots + backends
bash "$LLM" --smoke-all      # health-check every slot before a run
cat prompt.txt | bash "$LLM" critic_a    # run one critic; reply on stdout
```

If `--smoke-all` fails, identify the missing or broken slot and try to fix `providers.json` (see `docs/SETUP.md`) before starting. Validate that all three named slots are configured and that their models are from different vendors. If only two distinct-vendor slots are live after pre-flight, follow the explicitly degraded Step 3 route.



## When to invoke

- Large TZ marked `major`, new architecture, new authorization model, security-sensitive feature, choice between competing technologies, risky PR touching payments/auth/permissions.
- **Do NOT invoke** for bugfixes, UI tweaks, trivial refactors, or when the user has already expressed high confidence and said "just do it" — this is expensive and a waste of tokens on small changes.

## Input

Argument: either (a) path to a TZ file, or (b) a topic description. If no argument — ask: "What am I reviewing? Give me a path or a topic."

## Protocol

### Step 0 — Locate project conventions

Determine paths:
- If `.ai-context/` exists → `{TZ_DIR}=.ai-context`, `{REVIEWS_DIR}=.ai-context/reviews`.
- Else if `docs/specs/` or `docs/tz/` exists → use that; `{REVIEWS_DIR}=docs/reviews`.
- Else → create `docs/reviews/` at repo root.

Substitute `{TZ_DIR}` and `{REVIEWS_DIR}` everywhere below.


Resolve `LLM` and `providers.json` using the portable provider section. Smoke-test the
three named slots and record their model vendors before the first iteration. Repeat
after changing a backend or model. If a slot cannot be restored, apply Step 3's
degraded-review rule and record why.

### Step 1 — Read and extract open questions

Read the TZ (or draft a 1-page summary at `{TZ_DIR}/TZ_{slug}.md` if starting from a topic).

Extract 5-15 **open questions** — points where the TZ is silent, ambiguous, or has weak justification (embedding model choice, concurrent-write safety, rate-limit policy, etc.).

### Step 2 — Perplexity pre-review research (facts, not judgment)

For each open question that needs **current empirical evidence** (benchmarks, library versions, competitor behavior, CVEs) — research via Perplexity.

Order of preference (a 2026-08-18/22 comparison found that Perplexity's sonar-* API missed results found by Pro Search in the browser):
1. **If you have the connected browser and a Perplexity session** — use perplexity.ai for cited factual research. **If you have `/browser-llm`** — follow its hardened recipe (window-resize, verify-text-before-Enter, poll, citation extraction); **if you don't** — open a tab in the connected browser, enter the query, wait for the answer, and read back its text and citations.
2. **If you have web search** — use `WebSearch` or the host's equivalent. It requires no Perplexity subscription and is sufficient for version/quota/CVE/benchmark-style facts.
3. **If you have a configured Perplexity API** (`PERPLEXITY_API_KEY` or `perplexity_*` MCP tools) and neither earlier route is available — use it as the last resort and say «via Perplexity API — lower quality» in the report. Never start with the API when a browser or web search is available.

Never silently skip grounding. Record unavailable sources and any still-unverified claim.

Save to `{REVIEWS_DIR}/iter{N}_perplexity/OQ{i}_{slug}.md` with TL;DR, findings, source URLs.

**Do not send Perplexity judgment questions** ("is this architecture good?") — only factual queries with citations ("what's the current best multilingual embedding model for Ukrainian?").

### Step 2.5 — Pick model + reasoning depth per critic (added 2026-09-16)

Before 2026-09-16 every critic ran on whatever its CLI defaulted to — no model, no
effort flag, so we never knew what depth a review actually ran at, and the default
silently moved with each CLI release. Now the orchestrator decides explicitly, from
three signals it already has BEFORE launching:

| Signal | Codex (`-c model_reasoning_effort=`) | Claude (`--effort` + `--model`) | Third family |
|---|---|---|---|
| **Iter 1-2 AND risk-gate hit** (diff touches auth / payments / entitlements / DB schema / bulk send — the CLAUDE.md block-list) | `high` | `--effort high --model opus` | NIM nemotron, thinking ON |
| **Iter 1-2, no risk-gate hit** | `medium` | `--effort medium --model sonnet` | NIM nemotron, thinking ON |
| **Iter 3 (verification mode — blockers only)** | `medium` | `--effort low --model sonnet` | NIM nemotron, thinking OFF |
| Confidence pass (Filter 5b, `claude -p` meta-reviewer) | — | `--effort low --model sonnet` | — |


**If you have the listed backends and effort controls** — apply the table directly;
**if you don't** — use the same risk/iteration policy on the configured slots. The
portable dispatcher may not expose an effort flag for a backend. Record the actual
setting or `provider default / not exposed`, and record any model change after smoke-testing it.

Why not "always max": at 3 critics × 3 iterations, top effort multiplies wall-clock
×3-4 (codex high on a 60 KB TZ ≈ 20-30 min vs 5-8) and burns daily quotas the same run
still needs for the grounding and confidence passes. Iter 3's signal lives in the
FORMAT (blockers only), not in depth — measured 2026-08-11, when the blockers-only
pass caught 4 blockers the two full passes missed.

**Mandatory audit line.** Every iteration's progress line and the FINAL_SUMMARY must
name what the critics actually ran on, e.g. `critics: codex gpt-5.6 high / claude
opus high / nim nemotron thinking=on`. A review whose depth is not on record cannot be
compared with the next one, and the orchestrator must not be able to quietly drop a level.

**Verified flags (smoke-tested 2026-09-16, codex-cli 0.144.5 / claude 2.1.x / gemini 0.55.1):**
- codex: `-c model_reasoning_effort=high` → raw log prints `reasoning effort: high`. Works.
- claude: `claude -p --effort high|medium|low --model opus|sonnet`. Works.
- gemini: `-m gemini-3.1-pro-preview` / `-m gemini-3-flash-preview` are the live names
  (`gemini-2.5-pro` → ModelNotFoundError "no longer available to new users").

**Roster status 2026-10-25 — historical override (older trials below).**
In one run Claude login and Gemini quota were unavailable and NIM returned 404.
**If you have the bundled OpenRouter wrapper** — reproduce the fallback using
`bash <tz-review-dir>/or-critic.sh <prompt_file> <out_file> <high|low>`;
**if you don't** — configure the OpenRouter slot in `providers.json` and smoke-test it.
The run used two Codex models and an OpenRouter DeepSeek critic. This recorded
experiment had two model families and does not satisfy a normal three-family review.
Requested default `deepseek/deepseek-v4.1` is absent from the live catalog;
`or-critic.sh` explicitly resolves it to `deepseek/deepseek-v4.1-flash` and records
the actual model in `<out_file>.meta.json`. Second attempt: `z-ai/glm-5.3`.
Cost ≈ **$0.008 per bounded critic pass** (measured high-effort, 3,872 input +
9,458 completion tokens, including reasoning); ≈ $0.024 for three similar passes,
excluding retries and longer TZs. This spends existing OpenRouter credits, with
no top-up. Catalog prices: $0.02/M input, $1.00/M output; actual provider usage
can differ, so sum `attempts[].usage.cost` in metadata, including failed attempts.
Key: `OPENROUTER_API_KEY`; never print it. **If you have an older local key-file
setup** — export the key into that variable without echoing it; **if you don't** —
set it from your own provider credentials as described in `docs/SETUP.md`.
Timeout 900 s/request, at most two attempts; reject missing VERDICT or truncated
responses. Smoke and bounded 12-category review verified 2026-10-25.
**Diversity exception:** three critic slots, but only two distinct model families
(OpenAI + DeepSeek; or OpenAI + Z.ai on fallback). Do not claim compliance with
three-distinct-family review; restore Claude/Gemini to regain that invariant.

**Gemini slot — FIRST CHOICE since 2026-12-02: Antigravity CLI (subscription, no API billing).**
**If you have the Antigravity wrapper** (`~/.claude/tools/agy-worker.sh`, `agy` CLI) —
write the critic prompt to a file and run
`bash ~/.claude/tools/agy-worker.sh <work-dir> <prompt.md> <out.md> gemini-4-neon-high [source dirs…]`.
Rc 0 + non-empty `<out.md>` with a VERDICT = valid review. The wrapper OVERWRITES `<out.md>` with the
agent's final answer, so the prompt must ask for the review as the final answer, not as a file at that path.
Smoke-tested 2026-12-02: «AGY_CRITIC_OK», rc 0, ~20 s. Allowed use: Google's FAQ permits scripted `agy -p`
(re-checked 01.12.2026). Fallbacks in order: the API-key wrapper below → NIM.

**Roster status 2026-09-23 — historical Gemini recovery, with NIM fallback.**
The setup used pre-paid keys. **If you have a Gemini key-rotation wrapper** (e.g.
`~/.claude/tools/gemini-run.sh`) — call it with the prompt on STDIN:
`bash ~/.claude/tools/gemini-run.sh -m gemini-3.1-pro-preview -p ""`.
The wrapper tried keys by priority, quarantined an exhausted key for 6 h, logged
each call locally, and exited 3 when no key answered, so Step 3 fell back to NIM.
**If you have a key health script** (e.g. `~/.claude/tools/gemini-key.sh --check`) —
use it to distinguish 429 «ВИЧЕРПАНО» from transient overload; **if you don't** —
run the configured slot's smoke test and distinguish quota exhaustion from model
capacity in the diagnostic. **If you don't have a rotation wrapper** — start with the
`gemini-cli` slot and your own configured authentication; on failure, switch that slot
to a different available vendor via NIM or OpenRouter. Audit the family that actually answered.

**Roster status 2026-09-16 (history) — Gemini was out, NIM was the third family.** Both Gemini CLI
auth paths failed in one environment: API-key path (`~/.gemini/.env`) → 429 "prepayment
credits are depleted"; OAuth path (`GOOGLE_GENAI_USE_GCA=true`, isolated
`GEMINI_CLI_HOME`) → `IneligibleTierError: This client is no longer supported for
Gemini Code Assist for individuals … migrate to Antigravity`. Neither was fixable from
the CLI side. While prepay or a supported client was unavailable, the third distinct
family was **NVIDIA NIM**. **If you have the bundled NIM wrapper** — call
`bash <tz-review-dir>/nim-critic.sh <prompt> <out> <high|low>` (historical model
`nvidia/nemotron-3-super-120b-a12b`, free, 1.3 s round-trip on a smoke prompt,
`enable_thinking` toggled by the effort arg); **if you don't** — use a `nim` slot in
`providers.json` with an available third-vendor model. This kept the "3 DISTINCT FAMILIES"
invariant (OpenAI / Anthropic / NVIDIA-Nemotron) without a second `claude -p`.
`moonshotai/kimi-k2.6` returned 404 in that run. Check the configured model before using it.

### Step 3 — Parallel independent CLI reviews

**Design note — why parallel-independent, not debate:** 2025-2026 multi-agent research shows debate mode amplifies hallucination cascades and groupthink (22-61% anchoring rates in stateful/debate setups vs <10% in independent). For our task — finding a maximally diverse set of problems in a static artifact — independence wins. Debate is preferred for tasks where agents must converge on a single correct answer; that is not our task.

**Prompt design:** each reviewer gets the same 12-category (0-11) checklist (empirical +16pp coverage vs generic "review this code" per arxiv progressive-prompting study). Per-reviewer "lean especially on X" hints exploit comparative strengths without narrowing scope.

**Shared checklist** (`REVIEW_CHECKLIST`):

```
Go through EVERY category below. For each, either report findings or write "no issues found". Do not skip any category.

Every finding MUST cite the specific TZ section, heading, or paragraph it refers to (e.g., "Section 4.2", "heading 'Migration Plan'"). Findings without citation will be discarded.

0. JOB-TO-BE-DONE & SUCCESS CRITERIA — start here, before everything else. Does the TZ state a clear Job-to-be-Done (when [situation], [who] wants [what], so that [business outcome])? Are there explicit, measurable success criteria (numbers or observable consequences, not "works well")? Is there an explicit non-goals list — what the TZ deliberately does NOT do — placed next to the JTBD (flag its absence: without it scope creep is invisible)? Does every requirement trace back to the stated JTBD — flag requirements that serve no stated job, and jobs that no requirement serves. A TZ that fails this category is not reviewable on the merits of its details; say so explicitly.
1. SECURITY & AUTHORIZATION — authn/authz gaps, privilege escalation, IDOR, SSRF, secret handling, audit logging, rate limiting.
2. DATA MODEL & INTEGRITY — schema correctness, constraint gaps, race conditions, concurrent-write safety, migration risks, backfill strategy.
3. HIDDEN ASSUMPTIONS — things taken for granted without justification; tech choices without alternatives considered; "obvious" behavior that isn't.
   Stack check: TZ (and code, when reviewed) uses TypeScript, or the TZ explains a deviation for an explicit user language choice or the existing project's language.
4. SCOPE & COMPLEXITY — feature creep, over-engineering, missing MVP cutline, premature abstractions.
5. OPERATIONAL CONCERNS — monitoring, alerting, rollback plan, feature flags, migration safety, on-call runbook, cost envelope.
6. FAILURE MODES & EDGE CASES — partial failures, retries/idempotency, timeout behavior, adversarial input, load spikes, dependency outages.
7. TESTABILITY & VERIFICATION — how each requirement will be proven working; missing test strategy; unreachable states. Apply the REGENERATION TEST to each module the TZ touches: "if this file were deleted and an agent rewrote it from the TZ + docs + tests alone, what would break?" If the answer is "everything" — the knowledge lives in the code, not in the spec; flag it as a finding (the TZ must capture that intent).
8. MAINTAINABILITY & LONG-TERM COST — coupling, ownership boundaries, doc debt, reversibility of decisions.
9. USER EXPERIENCE (UX) — user flows end-to-end, silent failures visible to users, confusing error states, unnecessary steps, cognitive load, empty/loading/error states, accessibility (a11y, WCAG), i18n/l10n, mobile responsiveness, perceived performance.
10. USER INTERFACE (UI) — visual design consistency with existing design system, component reuse vs one-off styles, layout/spacing/typography, information hierarchy, color/contrast, interaction affordances (buttons look clickable, disabled states clear), form design, dark mode if applicable.
11. CONTRACT & INTERFACE — API stability, backward compat, versioning strategy, downstream consumer impact.

Output format:
- VERDICT: [ship-as-is | minor fixes | major rework | reject]
- FINDINGS BY CATEGORY (0-11): bullet each, label severity [critical | high | medium | low], include TZ citation.
- TOP 3 RISKS: ranked.
- QUESTIONS FOR AUTHOR: anything still ambiguous.
Be blunt. Do not soften.
```

**Invocation (parallel, each in `run_in_background`, with timeout + retry):**


**If you have the pack's dispatcher** — use the portable Step 3 below; **if you don't**
— first locate the repository, or use the direct CLI example with the same vendor,
output validation, timeout, and retry rules.

### Step 3 — Parallel independent critic reviews

Each reviewer is a critic **slot** (`critic_a/b/c`) dispatched through `llm-critic.sh` — so the same protocol runs whether a slot is backed by a local CLI, OpenRouter, or NIM. The per-reviewer "lean especially on X" hint is appended to the prompt, not tied to any particular vendor.

```bash
LLM="${TZ_LLM_CRITIC:-$HOME/tz-skills/lib/llm-critic.sh}"  # resolve at Step 0
REVIEW_CHECKLIST="<text above>"
TZ_CONTENT="$(cat -- "$TZ_FILE")"
# On iterations 2 and 3, prepend CHANGELOG (see Step 5.5):
# TZ_CONTENT="$(printf '%s\n\n%s' "$(cat -- "$CHANGELOG_FILE")" "$TZ_CONTENT")"

# Wrap each critic in timeout (10 min) + retry-once on nonzero exit.
# If a reviewer still fails after retry, log the failure and CONTINUE with the others —
# but NEVER present the result as a full 3-critic review. Rule (added 2026-09-01):
#   * 3 slots alive, 3 vendors → normal review.
#   * 2 slots alive, 2 DIFFERENT vendors → continue, and stamp EVERY verdict line and the
#     journal header with «⚠️ REVIEW DEGRADED: 2 of 3 critics ran (<which failed>)».
#   * <2 alive, or the survivors share a vendor → STOP. One model checking itself is an
#     echo, not a review. Print the smoke-test failure, point to SETUP.md (dead model id →
#     404/410 is the usual cause), and do not continue until fixed.
# A silent drop from 3 critics to 1 is exactly the "quiet success" this skill exists to catch.

# D is an absolute review directory. Use a fresh RUN_ID for every launch.
mkdir -p -- "$D"
run_reviewer() {
  local slot="$1" hint="$2" out="$3" prompt attempt=1
  prompt="${out%.md}_prompt.txt"
  printf '%s\n\n%s\n\n%s\n' "$TZ_CONTENT" "$REVIEW_CHECKLIST" "$hint" > "$prompt" || return 1
  while [ "$attempt" -le 2 ]; do
    if timeout 600 bash "$LLM" "$slot" "$prompt" > "$out" 2>"$out.err" &&
       [ -s "$out" ] && grep -q VERDICT "$out"; then
      echo "[$slot] ok on attempt $attempt"
      return 0
    fi
    echo "[$slot] attempt $attempt failed" >&2
    attempt=$((attempt+1))
    [ "$attempt" -gt 2 ] || sleep 5
  done
  echo "[$slot] FAILED after 2 attempts — skipping this reviewer for iter{N}" >&2
  echo "REVIEWER_FAILED_AFTER_RETRY" > "$out"
  return 1
}

# critic_a — hint: hidden assumptions (best for a fresh/no-context model)
if [[ " $ACTIVE_SLOTS " == *" critic_a "* ]]; then
  run_reviewer critic_a \
    "You have no prior context on this project. Lean especially on category 3 (hidden assumptions) since you see this cold — but cover all 12 (0-11)." \
    "$D/critic_a_${RUN_ID}_review.md" &
fi

# critic_b — hint: security/data-model
if [[ " $ACTIVE_SLOTS " == *" critic_b "* ]]; then
  run_reviewer critic_b \
    "Lean especially on categories 1 (security) and 2 (data model) — but cover all 12 (0-11)." \
    "$D/critic_b_${RUN_ID}_review.md" &
fi

# critic_c — hint: architecture/long-term cost/alternatives
if [[ " $ACTIVE_SLOTS " == *" critic_c "* ]]; then
  run_reviewer critic_c \
    "Lean especially on categories 4 (scope), 8 (maintainability), and propose alternative designs where you disagree — but cover all 12 (0-11)." \
    "$D/critic_c_${RUN_ID}_review.md" &
fi

wait
```

Set `TZ_FILE` to the specification being reviewed and `CHANGELOG_FILE` to the changelog for iterations 2 and 3. Set `ACTIVE_SLOTS` to the space-separated names that passed pre-flight, `D` to the absolute review directory, and `RUN_ID` to a fresh identifier. If a slot fails during review, inspect its output and stderr and apply the resilience rules below using the actual vendors of the completed reviews.

#### Direct CLI example

Use this example only in direct CLI mode. Set `WORK_DIR` to an authorized isolated directory and `CLI_RUN_DIR` to a fresh absolute run directory inside `{REVIEWS_DIR}/iter{N}_cli`. Build the three prompt files there before dispatch. Set `GEMINI_WRAPPER` and `NIM_CRITIC` to absolute paths only when the wrappers are available.

```bash
REVIEW_CHECKLIST="<text above>"
TZ_CONTENT="$(cat -- "$TZ_FILE")"
# On iterations 2 and 3, prepend CHANGELOG (see Step 5.5):
# TZ_CONTENT="$(printf '%s\n\n%s' "$(cat -- "$CHANGELOG_FILE")" "$TZ_CONTENT")"

# Wrap each CLI in timeout (10 min) + retry-once on nonzero exit.
# If a reviewer still fails after retry, log the failure and apply the portable 3/2/1 rule.
# Continue with 2 only when the two surviving reviews come from different vendors.

# VERIFIED CLI INVOCATIONS — smoke-tested 2026-06-23 (git-bash on Windows) against:
#   claude 2.1.186, codex-cli 0.128.0, gemini 0.42.0.
# The original spec's invocations were UNVERIFIED and fail on these versions. Corrections:
#   * Pass the prompt on STDIN from a per-reviewer file — never inline a multi-hundred-line
#     cyrillic TZ as a shell arg (blows arg-length/quoting limits; mangles non-ASCII).
#   * codex: `codex exec -`  (trailing dash = read prompt from stdin).
#   * gemini: `gemini --skip-trust` reading STDIN. Two gotchas: `gemini -p` with no value just
#     prints help, and in a NON-TRUSTED dir (e.g. a git worktree) gemini refuses to run without
#     `--skip-trust` (or env GEMINI_CLI_TRUST_WORKSPACE=true). It also warns about ripgrep/truecolor
#     on stderr — harmless; keep stdout/stderr separated so warnings don't pollute the review file.
#   * claude: `claude -p` reads the prompt from stdin when given no positional arg. Runs on the
#     applicable CLI subscription when configured (record actual cost; CLI and API billing differ).
#
# UPDATE 2026-07-26 (one review run) — codex appeared UNUSABLE; three
# hypotheses were recorded here (missing ripgrep / prompt size / pwsh exec wrapper).
# ALL THREE WERE WRONG — see the correction below. Kept only so nobody re-tests them.
#
# CORRECTION 2026-08-09 (iteration 1 of another review) — codex WORKS. The real blocker is
# codex's own built-in execpolicy: the raw log shows
#   `ERROR codex_core::tools::router: … rejected: blocked by policy`
# codex tries to read a large file in chunks through a pwsh loop, the policy cuts that
# command, and codex then spins silently and reports "could not read the file".
# Refuted directly: the WindowsApps pwsh alias runs fine from bash (exit 0); a 4 KB prompt
# failed exactly like a 60 KB one; ripgrep was never invoked in those runs.
# WORKING INVOCATION (verified, returns a full review):
#   timeout 1800 codex exec --ignore-user-config --skip-git-repo-check \
#     -s read-only -C "$WORK_DIR" -o /abs/out.md - < prompt.txt > raw.log 2>&1
#   * The blocked file reads came from execpolicy. Pass the complete TZ on stdin so the
#     critic can review the contents without a separate file read or broader permissions.
#   * `--ignore-user-config` — disables MCP servers from ~/.codex/config.toml (node_repl
#     crash-loops otherwise).
#   * `-o <file>` — codex can exit 0 with empty stdout; take the answer from the file.
#   * `-C "$WORK_DIR"` — use an authorized isolated directory with the TZ only. A large
#     monorepo with many worktree junctions made the critic crawl in this run.
#
# CONSEQUENCE — reviewer roster is back to 3 DISTINCT FAMILIES: claude, codex, gemini.
# Do NOT run two `claude -p` reviewers. The old `claude-sec` substitute existed ONLY
# because codex was thought dead; it burns tokens for weak evidence (same model family,
# so agreement between the two proves little) and in the one run where both were used it
# was also the least useful — it returned `minor-fixes` while all three others independently
# returned `major-rework`. If a fourth lens is genuinely wanted, run a SECOND codex with a
# different lean, not a second claude. (Operator note, 2026-08-10: two runs from
# the same family raise token cost without adding an independent vendor.)
#
# VALIDATION RULE (apply always): a reviewer "succeeded" only if the output file is
# non-empty AND contains the string `VERDICT`. Exit code 0 alone is NOT sufficient —
# codex returns 0 while writing nothing.
#
# UPDATE 2026-07-26 (same run, iterations 2-3) — three more hard-won rules:
#   4. ONE OUTPUT FILE PER RUN, never per reviewer-name. I relaunched claude into the same
#      `claude_review.md` while the first run was still writing → the file ended up SPLICED
#      from two different reviews (first half of one, tail of the other; the second review's
#      opening was lost for good). Both `>` redirections truncate at open, so concurrent
#      writers silently interleave. Use `<name>_<runid>_review.md`, or at minimum verify no
#      prior run is still alive before reusing a path.
#   5. RETRY IS NOT OPTIONAL, and prompt size is not a hard wall. The same ~61 KB inline
#      prompt that returned empty on attempt 1 SUCCEEDED on attempt 2 (both claude and
#      gemini). So large-prompt failures are flaky, not deterministic — always allow 2
#      attempts. Compact path-based prompts (~3-4 KB, "Read these files yourself") remain
#      strictly more reliable and are the default; keep them under ~5 KB.
#   6. GROUNDING EARNS ITS COST — do not skip Step 4. In this run grounding invalidated the
#      central mechanism of the highest-priority item in BOTH iterations (iter-1: a column
#      that is NULL in 1013/1013 prod rows; iter-2: a "map" that only resolves for 2 of 12
#      live enum values). Reviewers flagged the right areas but got the mechanism wrong both
#      times; only a SQL query against prod settled it. Corollary worth copying into the
#      reviewed TZ itself: "field exists in schema" != "field is populated", and "value
#      looks like a key" != "the mapping is unambiguous".
# First BUILD one prompt file per reviewer:
#   printf '%s\n\n%s\n\n%s\n' "$TZ_CONTENT" "$REVIEW_CHECKLIST" "$HINT" > .../<name>_prompt.txt
# where $HINT is the per-reviewer lean (claude=hidden-assumptions, codex=security+data-model,
# gemini=scope+maintainability+propose-alternatives). On iter 2/3 prepend the changelog to $TZ_CONTENT.

run_reviewer() {
  # args: <name> <prompt_file> <out_file> <cmd...>
  local name="$1" promptfile="$2" out="$3"; shift 3
  local attempt=1
  while [ $attempt -le 2 ]; do
    if timeout 600 "$@" < "$promptfile" > "$out" 2>"$out.err"; then
      if [ -s "$out" ] && grep -q VERDICT "$out"; then echo "[$name] ok on attempt $attempt"; return 0; fi
    fi
    echo "[$name] attempt $attempt failed; retrying after 5s" >&2
    sleep 5
    attempt=$((attempt+1))
  done
  echo "[$name] FAILED after 2 attempts — skipping this reviewer for iter{N}" >&2
  echo "REVIEWER_FAILED_AFTER_RETRY" > "$out"; cat "$out.err" >> "$out" 2>/dev/null
  return 1
}

D="$CLI_RUN_DIR"   # prompt files (<name>_prompt.txt) already built here per note above

# Depth comes from the Step 2.5 table — set these three BEFORE launching, and print them
# in the iteration progress line ("critics: codex high / claude opus high / nim thinking=on").
CODEX_EFFORT=high            # high | medium
CLAUDE_EFFORT=high; CLAUDE_MODEL=opus   # (high,opus) | (medium,sonnet) | (low,sonnet)
NIM_EFFORT=high              # high = thinking on | low = thinking off

# Fresh Claude — stateless, no session bias; hint: hidden assumptions
run_reviewer claude "$D/claude_prompt.txt" "$D/claude_review.md" \
  claude -p --effort "$CLAUDE_EFFORT" --model "$CLAUDE_MODEL" &
# Codex — hint: security/data-model. Keep the entire prompt on STDIN as described above.
run_reviewer codex "$D/codex_prompt.txt" "$D/codex_review.md" \
  bash -c 'codex exec --ignore-user-config --skip-git-repo-check -s read-only \
             -C "$1" -c model_reasoning_effort="$2" -o "$3" - >&2 && cat -- "$3"' \
  bash "$WORK_DIR" "$CODEX_EFFORT" "$D/codex_reply.md" &
# Third family — hint: architecture/long-term cost/alternatives.
# The private wrapper's key rotation kept this slot available across exhausted keys.
# If you have the rotation wrapper, select it. If not, use your configured Gemini CLI.
gemini_cmd=(gemini -p "")
if [ -n "${GEMINI_WRAPPER:-}" ]; then gemini_cmd=(bash "$GEMINI_WRAPPER" -p ""); fi
(
  run_reviewer gemini "$D/gemini_prompt.txt" "$D/gemini_review.md" "${gemini_cmd[@]}" ||
  {
    echo "[gemini] no usable review — falling back to NIM when configured" >&2
    if [ -n "${NIM_CRITIC:-}" ]; then
      cp "$D/gemini_prompt.txt" "$D/nim_prompt.txt"
      run_reviewer nim "$D/nim_prompt.txt" "$D/nim_review.md" \
        bash -c 'bash "$1" "$2" "$3" "$4" >&2 && cat -- "$3"' \
        bash "$NIM_CRITIC" "$D/nim_prompt.txt" "$D/nim_reply.md" "$NIM_EFFORT"
    fi
  }
) &

wait
```

> **Perplexity fallback (Steps 2 & 4):** if the Chrome MCP is unavailable (or perplexity.ai is
> logged out), use the built-in `WebSearch` tool for factual grounding (it is sufficient for
> version/quota/CVE-style facts). Verified working 2026-06-23. Save findings to
> `{REVIEWS_DIR}/iter{N}_perplexity/` as usual. Do NOT silently skip grounding.

**Resilience rules:**
- If 1 of 3 reviewers fails after retry → continue with 2 ONLY if their vendors differ. Log to `{REVIEWS_DIR}/iter{N}_cli/FAILURES.md`, surface to user in reconciliation, and mark every verdict line, iteration journal header, and the final summary with «⚠️ REVIEW DEGRADED: 2 of 3 critics ran (<which failed>)».
- If 2 of 3 fail, or the surviving vendors are the same → stop protocol, surface the smoke/dispatch errors for diagnosis, and point to `docs/SETUP.md`. Do not proceed with a single-reviewer "consensus".
- If the same reviewer fails across multiple iterations → prompt user to check CLI install / quota / auth or provider model availability before running further iterations.

**Hard isolation rules (preserve independence):**
- Reviewers NEVER see each other's outputs.
- Reviewers NEVER see the orchestrator's reconciliation.
- Reviewers NEVER see their own prior-iteration output. Each invocation is a fresh stateless session.
- The ONLY state carried across iterations is the curated changelog (Step 5.5) + updated TZ — both produced by orchestrator, not reviewers.

### Step 4 — Grounding loop (post-review verification)

Read all three review files (two in a declared degraded run). For each finding that makes a **factual claim** (CVE exists, library X has feature Y, benchmark Z shows N%, competitor does W) — verify via Perplexity or the Step 2 fallback before accepting into reconciliation.

Save verifications to `{REVIEWS_DIR}/iter{N}_grounding/F{i}_{slug}.md`: claim, source reviewer, verification result (confirmed / refuted / inconclusive), Perplexity sources.

Findings whose factual basis is **refuted** are flagged as hallucinated and excluded. Inconclusive findings are kept but marked.

Findings that are judgment/opinion (not factual claims) skip this step.

### Step 5 — Reconciliation & synthesis

Before synthesis, run two automated filters on every finding.

**Filter 5a — Citation validation (automated).** Every finding must cite a TZ section/heading. For each finding:
- Extract the cited section reference.
- Grep the TZ for that heading/section (`grep -n "^## Section 4.2" {TZ_DIR}/TZ_*.md` or equivalent for the project's heading style).
- If not found → finding is **hallucinated**, move to `{REVIEWS_DIR}/iter{N}_cli/hallucinations.md` with reviewer name and original text, DO NOT pass to synthesis.
- Findings without any citation at all → same treatment.

This catches the common failure where a reviewer invents a section number or misreads the TZ.

**Filter 5b — Confidence scoring (meta-LLM pass).** After citation validation, run a confidence-scoring pass:
- For each surviving finding, **if you have the direct Claude CLI profile** — ask `claude -p --effort low --model sonnet` (separate stateless invocation; this is a scoring pass, not a review — cheap depth on purpose); **if you don't** — ask one healthy slot with a fresh `bash "$LLM" critic_a scoring_prompt.txt` invocation (substitute a healthy slot if needed). Ask it to rate the finding on:
  - **Evidence strength** (1-5): is the cited section/content actually problematic, or is the reviewer misreading it?
  - **Actionability** (1-5): is it a specific change someone could make, or vague hand-waving?
  - **Severity match** (1-5): does claimed severity match the actual risk?
- Findings with average score ≥3.5 → pass to synthesis as "high-confidence".
- Findings with average score 2.0-3.4 → pass to synthesis as "medium-confidence, flag for user".
- Findings with average score <2.0 → move to `low_confidence.md`, exclude from synthesis unless user explicitly reviews.

The confidence pass is NOT voting — it's a meta-reviewer checking finding quality. Its own output is logged to `{REVIEWS_DIR}/iter{N}_cli/confidence_scores.md` for audit.

**Produce `{REVIEWS_DIR}/iter{N}_cli/RECONCILIATION.md`:**

- **High-confidence convergent** — ≥2 reviewers agreed, citations valid, confidence ≥3.5. Strong candidates for applying.
- **High-confidence divergent** — single reviewer, citation valid, confidence ≥3.5. Surface to user.
- **Medium-confidence** — flag for user judgment, don't auto-apply.
- **Rejected (citation failure)** — from Filter 5a, for audit.
- **Rejected (grounding failure)** — from Step 4 (factual claim refuted), for audit.
- **Rejected (low confidence)** — from Filter 5b, for audit.
- **Orchestrator synthesis** — what will actually change, with reasoning.

**Synthesis rules** (by critic ROLE, not vendor — roles come from the Step 3 per-slot hints (the direct CLI example uses Claude for hidden assumptions, Codex for security and Gemini or its fallback for architecture), so they hold whatever backend each slot uses):
- Security/entitlement critique from the security-leaning critic (`critic_b`) → accept by default even at medium confidence (asymmetric cost of being wrong).
- Architectural alternatives from the architecture-leaning critic (`critic_c`) → always flag for user if they change scope, never silently apply.
- "Hidden assumption" findings from the fresh/no-context critic (`critic_a`) → surface to user; especially valuable when that slot is a model with no project context.
- **Never majority-vote** — LLM biases correlate (and are strongest when two slots share a vendor), 2-of-3 agreement isn't truth. Synthesize with reasoning.

### Step 5.5 — Curated changelog (for next iteration)

After applying synthesis changes and producing `TZ_v{N+1}`:

1. Run `diff {REVIEWS_DIR}/iter{N}_cli/TZ_v{N}_snapshot.md {TZ_DIR}/TZ_*.md > {REVIEWS_DIR}/iter{N+1}_raw_diff.txt` for audit.
2. Use the diff as input when writing the curated changelog — don't describe from memory, describe from the actual diff.
3. Write `{REVIEWS_DIR}/iter{N+1}_changelog.md`:

```
=== CHANGES SINCE TZ v{N} (curated by orchestrator for next-iteration reviewers) ===

The following issues raised in iteration {N} have been addressed in TZ v{N+1}:

- [Section X.Y]: <change> → resolves: "<finding summary>"
- [Section A.B]: <change> → resolves: "<finding summary>"

The following were considered and explicitly rejected (with reasoning):
- "<finding>" — rejected because <reason>

=== END CHANGELOG ===
```

This changelog is prepended to the TZ when invoking reviewers in iteration {N+1}. **Design note — hybrid statefulness:** 2026 research (SynAnchors dataset, multi-agent benchmarks) shows pure stateless reviewers cause 15-25% "coherence loss" (re-raising resolved issues), while pure stateful reviewers show 22-61% anchoring bias. Hybrid — stateless reviewer + orchestrator-curated external state — avoids both. The changelog is the orchestrator's neutral narration of changes, not any reviewer's prior output, which preserves anti-anchoring.

### Step 6 — Update TZ

Apply synthesis to the TZ. Bump version `v{N}` → `v{N+1}`. Add a "Changes from v{N}" section at the top summarizing the delta (same content as Step 5.5 changelog is fine).

Snapshot each version: `{REVIEWS_DIR}/iter{N}_cli/TZ_v{N}_snapshot.md` before running the next review.

### Step 7 — Journal

Append to `{REVIEWS_DIR}/REVIEW_JOURNEY.md`:

```
{if degraded: ⚠️ REVIEW DEGRADED: 2 of 3 critics ran (<which failed>)}
## Iteration {N} — {YYYY-MM-DD}
**Topic:** {slug}
**TZ version:** v{N} → v{N+1}
**Critics ran on:** {slot / actual vendor / model / effort or thinking where exposed, for each critic}
**Verdict consensus:** {convergent verdict}
**Findings:** {critical / high / medium / low counts}
**Hallucinations caught (grounding):** {count}
**Key changes applied:** {3-5 bullets}
**Rejected findings:** {brief — what and why}
```

## Iteration policy — THREE iterations, mandatory

Run Steps 1-7 **exactly three times**. Same 12-category (0-11) checklist on every pass. The only things that change between iterations:
- The TZ itself (applied fixes from prior iteration).
- The curated changelog prepended on iter-2 and iter-3.

**Why three:** evidence supports multi-pass review; the TZ is different each pass so reviewers find new issues against the same checklist. Three is empirical default for diminishing returns.

**Early stop:** only if all three reviewers return "ship-as-is" with zero findings across all 12 categories (0-11), AND grounding found no hallucinations. Log "early convergence confirmed at iter{N}". Rare — default is complete all three.

**After iteration 3:** produce `{REVIEWS_DIR}/FINAL_SUMMARY.md` with: findings matrix (category × severity × iteration), accepted vs rejected, hallucinations caught, remaining known risks, final TZ version.

## Anti-patterns (don't do these)

- Running this for a bugfix, UI tweak, or trivial refactor — wasted tokens.
- Running it when the user already said "just do it" — respect their conviction.
- Enabling a debate round where reviewers see each other's outputs — introduces groupthink and cascade risk.
- Giving reviewers their own prior-iteration output — anchoring bias.
- Narrowing the checklist per iteration ("iter-2 = security only") — misses regressions in dropped categories.
- Majority-voting findings — LLM biases correlate; voting is not truth.
- Sending judgment questions to Perplexity — only facts with citations.
- Accepting factual claims without grounding-loop verification — hallucinations leak into TZ.
- Accepting findings that don't cite a TZ section — hallucinated findings are harder to detect without citation requirement.

## Known limitations (honest list)

Design trade-offs we consciously accepted; surface these if user expects otherwise.

- **Not battle-tested.** Zero real TZ runs at time of writing (2026-04-21). Dragons expected; expect to refine the protocol after first 2-3 real uses.
- **Orchestration is manual (by the live Claude session).** No deterministic code enforces step ordering — a sloppy orchestrator can skip the grounding loop. Mitigation: each step in this skill file is numbered explicitly; follow in order.
- **No industry-standard hallucination eval** (e.g., Vectara HHEM). Grounding loop uses Perplexity which is fine for factual claims but not calibrated like a dedicated hallucination evaluator. Upgrade path if this becomes a bottleneck.
- **No cost optimization.** One invocation = 9+ CLI calls × 3 iterations + N Perplexity queries + meta-LLM confidence pass. Assume tens of thousands of tokens per `/tz-review` run. Do not invoke casually.
- **No SWE-Bench or public benchmark validation.** Design is evidence-grounded in published research but the specific combination has not been benchmarked against alternatives on a standard test suite.
- **CLI-version fragile.** Depends on `claude -p`, `codex exec`, `gemini -p` flag shape. Breaks on major CLI version bumps.
- **Backend-fragile.** CLI slots depend on `claude -p` / `codex exec` / `gemini -p` flag shape (breaks on major CLI version bumps); API slots depend on the provider's model id still existing (OpenRouter/NIM delist models). `llm-critic.sh --smoke-all` at Step 0 catches both before a run.
- **No CI/PR integration.** For personal-use by a human orchestrator, not automated pipeline.

## Safety notes

- **CLI flags** (`claude -p`, `codex exec`, `gemini -p`) may vary by version. If a call errors, surface the error to the user once and ask for the correct flag rather than retrying blindly — then update this skill.
- **Sensitive TZs** (real API keys, tokens, credentials) — sanitize to `<REDACTED>` before piping to external CLIs. The three reviewers run in separate process spaces; assume anything sent is logged somewhere.
- **Backend flags / model ids** may change. If a critic call errors, surface the error once and ask the user to fix `providers.json` (or the CLI flag) rather than retrying blindly. `--smoke-all` is the pre-flight guard.
- **Sensitive TZs** (real API keys, tokens, credentials) — sanitize to `<REDACTED>` before sending to ANY critic. CLI slots run in separate processes; **API slots (OpenRouter/NIM) send your TZ to a third-party server** — assume anything sent is logged there. Do not point an API slot at a TZ containing live secrets.

- **Skill trust**: this skill is a thinking aid, not ground truth. Final decisions belong to the user. Always surface divergent findings and the orchestrator's reasoning so the user can override.

## Evidence base (as of 2026-04)

Design choices are grounded in:
- arxiv progressive-prompting study (25 open-source projects) — structured checklists raise coverage ~96.9% vs ~80.5% for generic prompts.
- 2025-2026 multi-agent research (aclanthology, NeurIPS, arxiv) — parallel independent review avoids debate-mode hallucination cascades and groupthink for diverse-finding tasks.
- SynAnchors dataset (2026) — 22-61% anchoring rates in stateful setups; hybrid stateless+external-state is 2026 best practice.
- OWASP "cascading failures in agentic AI" — grounding loops and spec-based validation recommended for correctness-sensitive multi-agent systems.

Research artifacts live in `{REVIEWS_DIR}/meta_skill_research/` for audit.

> **25.10.2026 18:40 (historical run):** Claude re-login worked in an authenticated browser, other sessions were unavailable, Gemini quota was exhausted, and NIM returned 404. **If you have the bundled OpenRouter wrapper** — use `or-critic.sh` for a configured independent fallback; **if you don't** — use an OpenRouter slot and smoke-test it. A path-only Codex prompt returned a hollow «reject» in that run. Pass the TZ content through a prompt file on STDIN and keep the read-only scope.
