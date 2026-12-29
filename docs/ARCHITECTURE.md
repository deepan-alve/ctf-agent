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

### Non-negotiables (hard requirements)

1. **Run on the Claude subscription.** The reasoning brain must use the Ultra
   plan limits through the Claude Agent SDK, not pay-per-token API credits.
   (Detail: section 5.1.)
2. **Govern system resources.** Never overload the machine. Size concurrent
   containers to host RAM and CPU so multiple runs do not thrash or OOM.
   (Detail: section 5.2.)
3. **Submit beyond CTFd.** Flag submission and challenge intake must work on
   other platforms (Hack The Box, arbitrary CTF sites, local), not only CTFd.
   (Detail: section 5.3.)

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
| Racing | `backend/agents/swarm.py` | spawns solvers, dedup+cooldown flag submit, bump loop, quota fallback | **extend (router + governor)** |
| Solver (subscription) | `backend/agents/claude_solver.py`, `codex_solver.py` | Claude SDK / Codex, native Bash redirected to Docker via PreToolUse hook | **extend (subscription env)** |
| Solver (API) | `backend/agents/solver.py` | pydantic_ai `Agent`, explicit `FunctionToolset`, model-agnostic | **extend (router model)** |
| Model resolve | `backend/models.py` | `provider/model_id[/effort]` specs, `resolve_model`, quota fallback map | **extend (deepseek provider)** |
| Sandbox | `backend/sandbox.py`, `sandbox/Dockerfile.sandbox` | aiodocker container, SYS_PTRACE, 16g, host.docker.internal, full toolset | **extend (governor-driven limits)** |
| Tools | `backend/tools/*.py` | bash/read/write/list/submit/web_fetch/webhook/check_findings/notify/view_image | keep, grow |
| Intake + submit | `backend/ctfd.py`, `poller.py`, `pull_challenges.py` | CTFd pull + poll + submit (hardcoded) | **replace (platform adapters)** |
| Prompts | `backend/prompts.py` | one generic solver prompt with category-aware hints | **extend (specialists)** |
| Config | `backend/config.py` | pydantic-settings `.env` | **extend (deepseek, platform, resource keys)** |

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
2. **No resource governor.** `cli.py` sizes the start semaphore as
   `max_challenges * len(models)` (default 10 x 5 = 50), each container capped at
   16g and 2 CPUs. On a 16-core / 27 GB laptop that is a huge overcommit. (5.2)
3. **Submission hardcoded to CTFd.** `ctfd.py` owns listing, solved detection,
   polling and submit. No HTB, no arbitrary site. (5.3)
4. **No specialist agents.** `build_prompt` adapts hints by category, but every
   solver is the same generic agent. No per-category prompt/toolset/model.
5. **No UI.** CLI only. `swarm.get_status()` and the JSONL traces already expose
   everything a dashboard needs.
6. **No knowledge base.** Traces are written then forgotten. No cross-solve
   learning or retrieval.
7. **Ephemeral evidence.** Findings live only in the message bus and traces. No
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

---

## 5. Runtime requirements: subscription, resources, submission

### 5.1 Run on the Claude subscription (required)

- Use `claude-sdk/*` specs. The Claude Agent SDK draws from the Ultra plan
  limits, no API spend.
- Auth: `claude setup-token` creates a token for `CLAUDE_CODE_OAUTH_TOKEN`
  (headless), or a logged-in `claude`.
- The solver env **must not** carry `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`:
  a present key overrides the subscription and bills per token. `ClaudeSolver`
  already sets `env={"CLAUDECODE": ""}`; extend that env to strip the API-key
  vars so the SDK uses the plan.
- Do not use `--bare` headless mode (it ignores the subscription, forces an API
  key).
- Plan-limit exhaustion is already handled: `QUOTA_FALLBACK` swaps `claude-sdk`
  to `bedrock` on `QUOTA_ERROR`. Keep that strictly as an overflow path.
- Ultra also grants 200 USD/month of API credits via a linked Console key; the
  DeepSeek fallback and any bedrock overflow can ride cheap keys / those credits.
- Note: the clean model-layer router (4A) needs the API path, so Claude-via-SDK
  uses handoff path (4B). Pure reasoning stays on the subscription; only refused
  steps touch DeepSeek.

### 5.2 Resource governor (required)

Today `cli.py` sets `max_containers = max_challenges * len(model_specs)` and feeds
that to `configure_semaphore()`, with each container at `Memory=16g` and
`NanoCpus=2`. With defaults that is 50 containers wanting 800 GB and 100 CPUs on a
27 GB / 16-core laptop. It will thrash or OOM.

Design a `ResourceGovernor` (new `backend/governor.py`):
- Read host cores (`os.cpu_count()`) and RAM (`/proc/meminfo`, no new dependency).
- Budget: `usable_ram = total * 0.7`, `usable_cores = total - 2` (desktop
  headroom; laptop-aware so one run never saturates the machine).
- Config: `per_container_ram` (default ~3-4g here, not 16g) and
  `per_container_cpus` (default 2).
- `max_concurrent = min(usable_ram // per_container_ram,`
  `usable_cores // per_container_cpus, configured_cap)`.
- The computed numbers feed the existing `configure_semaphore()` and each
  container's `Memory` / `NanoCpus`. No new plumbing in `sandbox.py`, just
  computed inputs instead of the naive product.
- Admission control already exists (solvers await the start semaphore before
  `sandbox.start()`); the governor just sets a sane bound.
- Optional dynamic throttle: sample live RAM/CPU, stop admitting new containers
  above a high-water mark, resume when it drops.
- Fits the "keep only essentials running, battery matters" rule: defaults stay
  conservative and containers are always torn down on stop (already the case).

### 5.3 Submission and platform adapters (required)

`ctfd.py` is hardcoded and is used directly by the coordinator,
`swarm.try_submit_flag`, `tools/core.do_submit_flag`, and the poller. Abstract it
behind a `Platform` protocol and inject the chosen adapter everywhere:

```python
# backend/platforms/base.py  (sketch)
class Platform(Protocol):
    async def list_challenges(self) -> list[Challenge]: ...
    async def solved_names(self) -> set[str]: ...
    async def pull_challenge(self, ch) -> str | None: ...   # None = no distfiles
    async def submit_flag(self, challenge, flag) -> SubmitResult: ...
    def supports_polling(self) -> bool: ...
```

Adapters:
- `CTFdPlatform` - wraps the existing client, no behaviour change.
- `HTBPlatform` - Hack The Box API for listing and flag submission.
- `GenericWebPlatform` - configured HTTP submit: endpoint, flag field,
  headers/cookies, success regex. Covers arbitrary CTF sites and flag pages.
- `LocalPlatform` - single challenge dir, no remote submit; verify against a
  known flag or just report. Polling disabled.

Selection: `--platform ctfd|htb|web|local` plus per-platform settings in
`config.py`. The coordinator's poller becomes optional (gated on
`supports_polling()`), so HTB/web/local run one-shot instead of polling.

---

## 6. Target architecture (where new pieces slot)

```
CLI  +  Web dashboard (new)
  |         ^ reads swarm.get_status() + tracer JSONL over a small HTTP API
  v
Coordinator  (unchanged)  <- Platform adapter injected (ctfd/htb/web/local)
  v
Resource governor (new): sizes concurrency to host RAM/CPU
  v
ChallengeSwarm
  |   -> Router layer (new): FallbackRoutingModel / REFUSAL handoff
  |   -> Specialist selector (new): pick prompt+toolset+models by category
  v
Solver x N   (Claude on subscription; DeepSeek fallback)
  |   -> Knowledge base (new): retrieve prior techniques into the prompt
  v
DockerSandbox (governor-driven memory/cpu limits)
  |
  +-> Evidence pipeline (new): persist per-solve writeup from the trace
```

| New module | Hooks into |
|------------|-----------|
| `agents/routing_model.py` + `REFUSAL` status | `solver.py`, `swarm.py`, `solver_base.py` |
| `is_refusal` classifier | new `refusal.py` |
| `governor.py` (resource budget) | `sandbox.configure_semaphore`, container `Memory`/`NanoCpus`, `cli.py` |
| `platforms/` (protocol + ctfd/htb/web/local) | replaces direct `ctfd.py` use in coordinator/swarm/tools/poller |
| subscription env hardening | `claude_solver.py` env (strip API-key vars) |
| specialist profiles (prompt + toolset + model set per category) | `prompts.py`, `swarm.py` model selection |
| web dashboard (FastAPI + small frontend) | `swarm.get_status()`, tracer JSONL, operator HTTP endpoint |
| knowledge base (sqlite + retrieval) | `prompts.build_prompt`, trace writer |
| evidence/writeup writer | `tracer`, swarm result path |

---

## 7. Roadmap (phased, cost-aware)

| Phase | Goal | Surface | Depends on |
|-------|------|---------|-----------|
| 0 | Stand up on the Ultra subscription: build sandbox image, `.env`, `claude setup-token`, **resource governor sized to this host**, solve one challenge | small | docker build, claude login |
| 1 | **Router MVP**: deepseek provider + `is_refusal` + swarm `REFUSAL` handoff | small, high value | phase 0 |
| 2 | Router (A): `FallbackRoutingModel` for the API path | small | phase 1 |
| 3 | **Platform adapters**: `Platform` protocol + HTB + generic-web + local submit | medium | phase 0 |
| 4 | Specialist agents: per-category prompt/toolset/model routing | medium | phase 0 |
| 5 | Web dashboard over existing status + traces | medium | phase 0 |
| 6 | Knowledge base: persist solves, retrieve into prompts | medium | phases 4-5 |
| 7 | Evidence/writeups + richer intake helpers | medium | phase 3 |

Rationale: the resource governor is in phase 0 because the first real run risks
overloading the machine, and the subscription auth is phase 0 because it is how we
pay for the brain. Phase 1 ships the differentiator with the smallest change
(rides the quota-fallback path). Everything after is additive.

---

## 8. Open decisions

- **Track upstream vs fork.** Contribute the router to `verialabs/ctf-agent` as a
  PR (the model-layer version is clean and upstream-friendly), keep a private fork
  for the product layer, or both.
- **API-path routing.** Subscription is the primary brain (decided). Still open:
  whether to also wrap the API path in `FallbackRoutingModel` for API-only runs,
  or rely only on the swarm-level handoff.
- **Per-container RAM default.** Pick the phase-0 default for this laptop (likely
  3-4g) and tune after measuring a real run.
- **Dashboard stack.** FastAPI plus a light frontend, reusing the operator HTTP
  endpoint pattern.
- **Naming.** Keep `ctf-agent-two`, or rename for the product.

---

## 9. What we deliberately leave out

- No real-target scope/authorization/recording-proxy layer. CTF only.
- No change to the sandbox isolation model; it is already solid
  (per-solver container, SYS_PTRACE for debugging, internal-network fetch block).
