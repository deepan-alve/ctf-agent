# Architecture and Roadmap

Design overlay for turning `ctf-agent` (internal name `ctf-agent-two`) into a
product-grade autonomous CTF tool, in the spirit of Strix / ARTEX but aimed only
at CTF. This is a design document. Nothing here is built yet.

The one differentiator we lead with: a **refusal router with context handoff** to
an uncensored model, which none of the open tools (Strix, ARTEX, CAI, PentAGI)
have.

---

## 1. Vision in one line

Strix/ARTEX-grade polish and completeness, for CTF, on this engine. Keep the
agent runtime, add the product layer (router, specialist agents, dashboard,
knowledge base, cleaner intake and writeups).

Scope stays CTF only. CTF targets are authorized and sandboxed by design, so we
do **not** build the pentest-style scope and authorization machinery that a real
target tool would need. That keeps this smaller than cloning Strix.

---

## 2. The engine we inherit (as-is)

```
CLI (ctf-solve / ctf-msg)
  |
  v
Coordinator  (Claude Agent SDK  OR  Codex)    <- an LLM that runs the competition
  |   + CTFdPoller (pulls challenges, detects solves every 5s)
  |   + operator HTTP endpoint (mid-run messages: ctf-msg)
  v
ChallengeSwarm   (one per challenge)
  |   races N solvers, first confirmed flag wins, shares findings on a message bus
  v
Solver x N       (one per model_spec)
  |
  v
DockerSandbox    (one container per solver, full CTF toolset)
```

Cross-cutting: `CostTracker`, `LoopDetector`, `SolverTracer` (JSONL traces),
`ChallengeMessageBus` (append-only findings with per-model cursors).

### Component map

| Area | Files | Role | Plan |
|------|-------|------|------|
| Entry | `backend/cli.py` | Click CLI, single-challenge and coordinator modes | keep, extend flags |
| Orchestration | `backend/agents/coordinator_*.py`, `coordinator_loop.py`, `coordinator_core.py` | LLM coordinator, event loop, poller glue, operator HTTP | keep |
| Racing | `backend/agents/swarm.py` | spawns solvers, dedup+cooldown flag submit, bump loop, quota fallback | **extend (router hook)** |
| Solver (subscription) | `backend/agents/claude_solver.py`, `codex_solver.py` | Claude SDK / Codex, native Bash redirected to Docker via PreToolUse hook | keep |
| Solver (API) | `backend/agents/solver.py` | pydantic_ai `Agent`, explicit `FunctionToolset`, model-agnostic | **extend (router model)** |
| Model resolve | `backend/models.py` | `provider/model_id[/effort]` specs, `resolve_model`, quota fallback map | **extend (deepseek provider)** |
| Sandbox | `backend/sandbox.py`, `sandbox/Dockerfile.sandbox` | aiodocker container, SYS_PTRACE, 16g, host.docker.internal, full toolset | keep |
| Tools | `backend/tools/*.py` | bash/read/write/list/submit/web_fetch/webhook/check_findings/notify/view_image | keep, grow |
| Intake | `backend/ctfd.py`, `poller.py`, `pull_challenges.py` | CTFd pull + poll; single local dir mode | **extend (adapters)** |
| Prompts | `backend/prompts.py` | one generic solver prompt with category-aware hints | **extend (specialists)** |
| Config | `backend/config.py` | pydantic-settings `.env` | **extend (deepseek keys)** |

### Model specs and billing fit

Specs are `provider/model_id[/effort]`:
- `claude-sdk/*` and `codex/*` use their own SDK solvers, subscription-first.
  On the user's Ultra plan these draw from **plan usage limits** through the
  `claude` / `codex` CLIs, no API credits.
- `bedrock/*`, `azure/*`, `zen/*`, `google/*` go through the pydantic_ai solver
  with API keys.

There is already a fallback concept: `QUOTA_FALLBACK` in `swarm.py` maps a
subscription provider to an API provider and, on `QUOTA_ERROR`, swaps the solver
in place while **reusing the same container**. The refusal router reuses exactly
this machinery.

---

## 3. Gaps vs a Strix/ARTEX-grade CTF tool

1. **No refusal routing.** A refusal just ends the turn as `GAVE_UP`; the swarm
   then bumps with sibling insights. Only `QUOTA_ERROR` triggers a provider
   switch. This is our headline feature (section 4).
2. **No specialist agents.** `build_prompt` adapts hints by category, but every
   solver is the same generic agent. No per-category prompt/toolset/model.
3. **No UI.** CLI only. `swarm.get_status()` and the JSONL traces already expose
   everything a dashboard needs.
4. **No knowledge base.** Traces are written then forgotten. No cross-solve
   learning or retrieval.
5. **Thin intake.** CTFd pull + one local dir. No HTB, no drag-a-binary, no
   pcap/misc helpers.
6. **Ephemeral evidence.** Findings live only in the message bus and traces. No
   per-solve writeup artifact.

---

## 4. Headline feature: refusal router with context handoff

### What happens on a stall today

No refusal detection exists anywhere. In both solvers a refusal looks like a
normal turn that ended without a flag, so the status is `GAVE_UP` and the swarm
eventually bumps the solver with sibling insights. The uncensored model never
gets the refused step; another racer just has to win instead.

### Design

Two integration points, because we have two solver families.

**(A) Model-layer router for the API path (the clean one).**
A `FallbackRoutingModel` that wraps a primary pydantic_ai `Model`. It forwards
each request to the primary, inspects the response, and on a refusal re-issues
the **same request** (same full message history) to the uncensored fallback,
returning the fallback's response to the `Agent`. The agent loop never knows a
swap happened, and context is preserved for free because `request()` already
receives the whole message history. This is the "proper routing with context
handoff" we want.

```python
# backend/agents/routing_model.py  (sketch)
class FallbackRoutingModel(Model):
    def __init__(self, primary: Model, fallback: Model, is_refusal):
        self._primary, self._fallback, self._is_refusal = primary, fallback, is_refusal

    async def request(self, messages, settings, params):
        resp = await self._primary.request(messages, settings, params)
        if self._is_refusal(resp):          # same messages -> full context handoff
            resp = await self._fallback.request(messages, settings, params)
        return resp
    # (streaming path wraps request_stream the same way)
```

Wiring: `Solver.start()` builds `resolve_model(spec)`. When a routing fallback is
configured, wrap it: `model = FallbackRoutingModel(primary, resolve_model(fallback_spec), is_refusal)`.

**(B) Swarm-level handoff for the subscription (SDK) path.**
The Claude/Codex SDK solvers cannot be wrapped as a pydantic_ai `Model`. For them
we mirror the existing quota path: add a `REFUSAL` status that
`run_until_done_or_gave_up` returns when it detects a refusal, and in
`ChallengeSwarm._run_solver_loop` handle `REFUSAL` like `QUOTA_ERROR`: detach the
container, create a `deepseek` pydantic solver on the **same sandbox**, seed it
with the trace summary plus the refused objective (via `bump`), and continue.
Context handoff here is coarser than (A) but reuses proven machinery.

This gives the best of both: the subscription brain (Claude on Ultra plan limits)
does the reasoning, and the uncensored DeepSeek handles only the steps it refuses.

### Refusal detection

A conservative `is_refusal(text, turn_had_tool_calls)` classifier. Fire only when
the turn ended with no flag, made no meaningful tool call, and the final text
matches refusal signatures. Conservative on purpose: a false positive wastes a
fallback call, and most `GAVE_UP` turns are not refusals.

### DeepSeek provider

Add a `deepseek/<model>` case in `resolve_model`, identical in shape to `zen`:
an `OpenAIModel` with `base_url` and `api_key` pointed at the uncensored host
(DeepSeek V4.1-Flash build). Add `deepseek_api_key` and `deepseek_base_url` to
`config.py` and `.env.example`.

### Billing

Primary = `claude-sdk/claude-opus-4-6` on Ultra plan limits (no API spend).
Fallback = `deepseek/<uncensored>` on a cheap host key. Costs land in two
different buckets, both cheap.

---

## 5. Target architecture (where new pieces slot)

```
CLI  +  Web dashboard (new)
  |         ^ reads swarm.get_status() + tracer JSONL over a small HTTP API
  v
Coordinator  (unchanged)
  v
ChallengeSwarm
  |   -> Router layer (new): FallbackRoutingModel / REFUSAL handoff
  |   -> Specialist selector (new): pick prompt+toolset+models by category
  v
Solver x N
  |   -> Knowledge base (new): retrieve prior techniques into the prompt
  v
DockerSandbox (unchanged)
  |
  +-> Evidence pipeline (new): persist per-solve writeup from the trace
```

| New module | Hooks into |
|------------|-----------|
| `agents/routing_model.py` + `REFUSAL` status | `solver.py`, `swarm.py`, `solver_base.py` |
| `is_refusal` classifier | `models.py` or a new `refusal.py` |
| specialist profiles (prompt + toolset + model set per category) | `prompts.py`, `swarm.py` model selection |
| web dashboard (FastAPI + small frontend) | `swarm.get_status()`, tracer JSONL, operator HTTP endpoint |
| knowledge base (sqlite + retrieval) | `prompts.build_prompt`, trace writer |
| intake adapters (HTB, local drag, pcap/misc) | `ctfd.py` sibling modules, `cli.py` |
| evidence/writeup writer | `tracer`, swarm result path |

---

## 6. Roadmap (phased, cost-aware)

| Phase | Goal | Surface | Depends on |
|-------|------|---------|-----------|
| 0 | Stand up locally: build sandbox image, `.env`, solve one challenge on the Ultra plan | small | docker build, `claude` login |
| 1 | **Router MVP**: deepseek provider + `is_refusal` + swarm `REFUSAL` handoff | small, high value | phase 0 |
| 2 | Router (A): `FallbackRoutingModel` for the API path, clean per-request handoff | small | phase 1 |
| 3 | Specialist agents: per-category prompt/toolset/model routing | medium | phase 0 |
| 4 | Web dashboard over existing status + traces | medium | phase 0 |
| 5 | Knowledge base: persist solves, retrieve into prompts | medium | phases 3-4 |
| 6 | Intake adapters + per-solve writeups | medium | phase 0 |

Rationale: phase 1 is the smallest change that ships the differentiator, and it
rides the existing quota-fallback path, so it is low risk. Everything else is
additive and can land in any order after phase 0.

---

## 7. Open decisions

- **Track upstream vs fork.** Contribute the router to `verialabs/ctf-agent` as a
  PR (model-layer version is clean and upstream-friendly), or keep a private fork
  for our product layer, or both (PR the router, fork the product).
- **How hard to lean on the subscription brain.** SDK path keeps Claude on Ultra
  plan limits but cannot use the clean model-layer router; the API path can route
  cleanly but spends the Ultra API credits. Likely: SDK reasoning + DeepSeek
  fallback via path (B) first, add path (A) for API-only runs.
- **Dashboard stack.** FastAPI + a light frontend, reusing the existing operator
  HTTP endpoint pattern.
- **Naming.** Keep `ctf-agent-two`, or rename for our product.

---

## 8. What we deliberately leave out

- No real-target scope/authorization/recording-proxy layer. CTF only.
- No change to the sandbox isolation model; it is already solid
  (per-solver container, SYS_PTRACE for debugging, internal-network fetch block).
