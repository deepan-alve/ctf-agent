# Roadmap

Decision: build in **Python**, on the `verialabs/ctf-agent` engine, with our
product layer on top. This file is the phase-by-phase plan and the end goal
state. See `ARCHITECTURE.md` for the engine map and module-level design.

Status: Phases 0-7 built on this machine (branch design/arch-roadmap),
validated at unit and smoke level. The live refusal-router test is pending a
DeepSeek host key, and specialist solve-rate is not yet benchmarked. Not
pushed (origin is the upstream verialabs repo).

Each phase lists: **Goal**, **In it** (the work), **Done when** (exit test),
**Depends on**.

---

## Phase 0 - Stand up and make it safe

**Goal:** prove the engine runs on the Claude subscription and solves a
challenge, without overloading the machine.

**In it:**
- Build the sandbox image: `docker build -f sandbox/Dockerfile.sandbox -t ctf-sandbox .`
- `uv sync` the Python 3.14 project.
- Subscription auth: `claude setup-token` to get `CLAUDE_CODE_OAUTH_TOKEN`, and
  make sure the solver env has `ANTHROPIC_API_KEY` stripped so the brain uses the
  Ultra plan limits, not API credits.
- Build the `ResourceGovernor` (`backend/governor.py`): compute `max_concurrent`,
  per-container RAM and CPU from host cores and `/proc/meminfo`. Wire it into
  `cli.py` `configure_semaphore()` and the container limits, replacing the naive
  `10 x 5 = 50` containers at 16g default.
- Minimal `.env`; run in single-challenge (local) mode first.
- Solve one known local challenge end to end.

**Done when:** one challenge is solved locally, on the subscription, and the live
container count stays within the governor's cap (machine not thrashed).

**Depends on:** nothing. This is the foundation.

---

## Phase 1 - Refusal router MVP (the differentiator)

**Goal:** when the Claude brain refuses a step, hand it to the uncensored
DeepSeek model with context, so the solve continues instead of stalling.

**In it:**
- Add a `deepseek/<model>` provider to `resolve_model` (OpenAI-compatible
  `base_url` + key), plus `config.py` and `.env.example` keys.
- `is_refusal()` classifier (conservative: turn ended, no flag, no real tool call,
  refusal signature).
- Add a `REFUSAL` status and handle it in `ChallengeSwarm._run_solver_loop` the
  same way `QUOTA_ERROR` is handled: swap to a DeepSeek solver on the **same
  container**, seed it with the trace summary and the refused objective, continue.

**Done when:** a challenge that triggers a Claude refusal gets that step completed
by DeepSeek and the run proceeds. Verified on a refusal-triggering case.

**Depends on:** Phase 0.

---

## Phase 2 - Clean model-layer router

**Goal:** transparent, per-request refusal routing for the API-model path, with
full context preserved automatically.

**In it:**
- `backend/agents/routing_model.py`: a `FallbackRoutingModel(Model)` wrapping a
  primary pydantic_ai model. On a refusal it re-issues the **same messages** to
  the fallback and returns that, so the agent loop never knows. Handle the
  streaming path too.
- Wire it into `Solver.start()` when a fallback spec is configured.

**Done when:** API-path solvers route refusals at the model layer with no loss of
message history and no change to the agent loop.

**Depends on:** Phase 1.

---

## Phase 3 - Platform adapters (submit beyond CTFd)

**Goal:** list, pull and submit on platforms other than CTFd.

**In it:**
- `backend/platforms/base.py`: a `Platform` protocol (`list_challenges`,
  `solved_names`, `pull_challenge`, `submit_flag`, `supports_polling`).
- Adapters: `CTFdPlatform` (wrap the existing client), `HTBPlatform` (Hack The Box
  API), `GenericWebPlatform` (configured endpoint + flag field + headers +
  success regex), `LocalPlatform` (local dir, verify or report, no remote submit).
- Inject the chosen adapter everywhere `CTFdClient` is used now (coordinator,
  `swarm.try_submit_flag`, `tools/core.do_submit_flag`). Make the poller optional
  via `supports_polling()`.
- `--platform ctfd|htb|web|local` plus per-platform config.

**Done when:** a flag submits successfully via HTB and via one generic site, plus
local verify, all through the same interface.

**Depends on:** Phase 0.

---

## Phase 4 - Specialist agents

**Goal:** solve each category with an agent tuned for it, instead of one generic
solver.

**In it:**
- Per-category profiles (pwn, rev, crypto, web, forensics, misc): a tailored
  prompt, a toolset subset, and a model/effort set.
- `ChallengeSwarm` picks the profile from `meta.category`.

**Done when:** category challenges route to their specialist profile and solve
rate on a sample set beats the generic solver.

**Depends on:** Phase 0.

---

## Phase 5 - Web dashboard

**Goal:** watch and inspect runs live in a browser.

**In it:**
- A FastAPI service exposing `swarm.get_status()` and the tracer JSONL over HTTP.
- A light frontend: live solvers, traces, cost, flags. Reuse the existing operator
  HTTP endpoint to send hints mid-run.

**Done when:** a live run is watchable and its traces readable in a browser.

**Depends on:** Phase 0 (best after 3 and 4).

---

## Phase 6 - Knowledge base

**Goal:** learn across solves so later challenges benefit from earlier ones.

**In it:**
- Persist solved traces and techniques to sqlite.
- Retrieval that injects relevant prior solves into `build_prompt`.

**Done when:** a new challenge's prompt is augmented with relevant past solves and
it measurably helps.

**Depends on:** Phases 4 and 5.

---

## Phase 7 - Evidence and richer intake

**Goal:** clean outputs and easy inputs.

**In it:**
- A per-solve writeup artifact generated from the trace.
- Intake helpers: drag a binary, pcap/misc inputs, HTB pull.

**Done when:** each solve emits a clean writeup and intake covers the common cases.

**Depends on:** Phase 3.

---

## Goal state (end of all)

A self-hosted, product-grade autonomous CTF tool that:

- **Runs its brain on your Claude Ultra subscription** (no per-token bleed), with
  an **uncensored DeepSeek fallback** that transparently handles any refused step
  with full context. This is the capability no other open tool has.
- **Never overloads the machine:** a resource governor sizes container concurrency
  to host RAM and CPU, laptop-safe by default.
- **Solves across all CTF categories** via specialist agents, each in an isolated
  Docker sandbox with a full toolset.
- **Submits and pulls on CTFd, HTB, arbitrary sites, and local**, through one
  interface.
- **Is watchable and inspectable live** via a web dashboard, **learns across
  solves** via a knowledge base, and **emits a clean writeup** per solve.
- Stays **CTF-scoped** (authorized and sandboxed by design), **in Python**, on the
  `verialabs/ctf-agent` engine, with our product layer on top.

Sequencing logic: Phase 0 makes it safe to run and pays for the brain. Phase 1
ships the differentiator with the smallest change. Everything after is additive
and can be reordered.
