# Build Roadmap (Rust, greenfield)

Decision: build the tool fresh in **Rust**. No Python. The Python `ctf-agent`
(`verialabs/ctf-agent`) is a **reference only**, not a dependency. The design is in
[ARCHITECTURE.md](ARCHITECTURE.md); this file is the phased build plan and the
goal state.

Working name: `ctfr` (final name TBD). The Rust project gets its own `~/code/<name>`
folder when Phase 0 starts; this repo stays as the reference clone.

The reusable, language-neutral asset we keep from the Python is the **sandbox
Docker image** (`sandbox/Dockerfile.sandbox` plus the toolset list). Everything
else is reimplemented.

---

## Goal state (what exists when every phase is done)

A single Rust binary plus one Docker sandbox image that:

1. Autonomously solves CTF challenges across every category (pwn, rev, crypto,
   web, forensics, stego, misc) by racing a swarm of model-backed solvers, each
   in its own isolated container.
2. Runs the reasoning brain on the **Claude Ultra subscription** (via the `claude`
   CLI plus a Rust MCP sandbox server), with an **uncensored DeepSeek fallback**
   reached through the refusal router, so a refusal never blocks a solve.
3. **Governs host resources**: container concurrency is sized to real RAM and CPU,
   so a run never thrashes or OOMs the machine.
4. **Submits on any platform**: CTFd, Hack The Box, arbitrary web sites, and local
   challenges, through pluggable adapters.
5. Routes each challenge to a **category specialist** (tuned prompt, toolset, and
   model set).
6. Exposes a **live web dashboard** to watch and steer runs (swarms, solvers,
   steps, flags, cost) and a **knowledge base** that learns across solves.
7. Emits a clean **writeup** per solved challenge.

---

## Crate layout (workspace)

| Crate | Responsibility |
|-------|----------------|
| `ctfr-core` | Domain types (Challenge, Flag, SolverResult, status), shared traits |
| `ctfr-sandbox` | Docker sandbox via `bollard` + the resource governor |
| `ctfr-brain` | Drive `claude` / `codex` CLIs on subscription + the Rust MCP sandbox server |
| `ctfr-models` | API model clients (OpenAI-compatible/DeepSeek, Anthropic, bedrock) + refusal router |
| `ctfr-agent` | Solver loop, swarm, coordinator, message bus, loop detect, prompts, specialists |
| `ctfr-platforms` | `Platform` trait + CTFd / HTB / GenericWeb / Local adapters |
| `ctfr-kb` | Knowledge base (sqlite via `sqlx`) |
| `ctfr-web` | `axum` dashboard API + light frontend |
| `ctfr-cli` | `clap` binary that wires it together |

Baseline crates: `tokio`, `serde`, `tracing`, `anyhow`/`thiserror`, `reqwest`,
`bollard`, `sysinfo`, `clap`, `sqlx`, `axum`.

---

## Phases

Each phase ends in a **demonstrable milestone**. The spine (0 to 3) is sequential;
4 to 8 are mostly independent after 3 and can reorder; 9 is last.

### Phase 0 - Foundation: sandbox + governor
- Cargo workspace and crate skeleton; config (env + file), logging, errors, async runtime.
- `ctfr-sandbox`: container start/exec/read/write/stop and orphan cleanup via `bollard`.
- Port the existing `Dockerfile.sandbox` CTF toolset image (it is language-neutral).
- **Resource governor**: read host cores and RAM (`sysinfo`), compute
  `max_concurrent` from a RAM/CPU budget, set per-container `Memory`/`NanoCpus`,
  enforce an admission semaphore.
- **Done when:** `ctfr sandbox exec "<cmd>"` runs inside a governed container and N
  parallel execs never exceed the budget. No LLM yet.

### Phase 1 - Subscription brain, single solve
- `ctfr-brain`: a Rust **HTTP MCP server** exposing sandbox tools
  (`exec/read/write/list/submit_flag/notify`) backed by Phase 0. HTTP, not stdio,
  because Claude Code launches stdio servers itself from the config `command`; an
  HTTP server keeps the container and governor state in our own process.
- Driver runs `claude -p` headless on the Ultra subscription pointed at that server
  via `--mcp-config` + `--strict-mcp-config`, with
  `--output-format stream-json --verbose` parsed for tool-use / tool-result /
  result events. Multi-turn via `--resume <session_id>` (one process per turn),
  not the undocumented stream-json stdin format.
- **No host tools:** run with `--tools ""` so every action goes through the MCP
  sandbox. CTF distfiles are untrusted input; the brain never gets the host shell.
- **Subscription hardening:** auth via `CLAUDE_CODE_OAUTH_TOKEN`
  (`claude setup-token`); strip `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` /
  cloud-provider vars from the child env (any present key overrides the plan and
  bills per token); set `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`; **pin the CLI version
  and never use `--bare`** (it ignores the OAuth token and is slated to become the
  `-p` default).
- Keep cwd controlled with `--setting-sources user`: a challenge's own
  `.claude/settings.json` must never be trusted (workspace-trust would run its hooks).
- One-solver loop over one local challenge; cost/usage capture; JSONL trace;
  prompt builder.
- **Done when:** one local challenge is solved end to end on the subscription and
  the flag is verified. First "it actually works" milestone.
- Status: feasibility **confirmed** against the Claude Code docs (MCP, tool
  restriction, stream-json and hooks all work headless while staying on the plan).

### Phase 2 - Refusal router + DeepSeek fallback
- `ctfr-models`: OpenAI-compatible client for the uncensored DeepSeek host
  (+ Anthropic / bedrock if we want overflow).
- `is_refusal` classifier (conservative: turn ended, no tool call, refusal signature).
- Router: for the CLI brain, a `REFUSAL` handoff that reconstructs context and
  continues on DeepSeek in the same container; for the API path, a transparent
  model wrapper that re-issues the same request to the fallback.
- **Done when:** a refused step is auto-completed by DeepSeek with full context, no
  manual intervention. The differentiator is live.

### Phase 3 - Swarm + coordination
- `ctfr-agent`: `ChallengeSwarm` races N solvers, first confirmed flag wins, rest
  cancelled.
- Message bus (shared findings + per-model cursors); bump-on-gaveup with sibling
  insights; loop detector; dedup + escalating-cooldown flag submission.
- Coordinator: spawn/track swarms, governor-aware capacity, operator messaging.
- **Done when:** several models race one challenge, share findings, respect the
  resource budget, and the first confirmed flag wins.

### Phase 4 - Platform adapters (submit beyond CTFd)
- `ctfr-platforms`: `Platform` trait (list / solved / pull / submit /
  supports_polling) and adapters: CTFd, HTB, GenericWeb (configured endpoint,
  flag field, success regex), Local.
- Poller becomes optional (gated on `supports_polling`); `--platform` selection.
- **Done when:** a challenge is solved and submitted on HTB and one arbitrary web
  CTF, plus local, not only CTFd.

### Phase 5 - Specialist agents
- Per-category profiles: prompt + toolset + model set + effort, selected by
  challenge category, with category tool guidance (pwn: pwntools/gdb/angr; crypto:
  sage/RsaCtfTool; etc.).
- **Done when:** each category routes to a tuned profile instead of one generic agent.

### Phase 6 - Web dashboard
- `ctfr-web`: `axum` API over swarm status + trace stream + cost; a light frontend
  showing live swarms/solvers/steps/flags/cost; an operator-hint input.
- **Done when:** a live run can be watched and steered from the browser.

### Phase 7 - Knowledge base
- `ctfr-kb`: sqlite store of solved traces and techniques; retrieval into prompts
  (keyword first, embeddings later).
- **Done when:** a retrieved past technique measurably helps a later solve.

### Phase 8 - Evidence + intake polish
- Per-solve writeup artifact generated from the trace; intake helpers (drop a
  binary to start a solve, pcap/misc helpers).
- **Done when:** every solve emits a clean writeup and a dropped binary starts a
  solve with no CTFd.

### Phase 9 - Hardening + release
- Tests (unit + a couple of integration solves against known challenges), CI,
  docs, single static-binary release, example configs.
- **Done when:** `cargo build --release` yields one binary, CI is green, and the
  docs cover setup on the subscription.

---

## Critical path and ordering

```
0 Foundation ──> 1 Subscription solve ──> 2 Router ──> 3 Swarm ──┬─> 4 Platforms
                                                                 ├─> 5 Specialists
                                                                 ├─> 6 Dashboard
                                                                 ├─> 7 Knowledge base
                                                                 └─> 8 Evidence/intake
                                                                        └─> 9 Hardening
```

Phases 0 to 3 are the spine and must land in order (each needs the previous).
Phases 4 to 8 are additive and can be reordered or parallelised. Phase 9 closes.

The product is **usable after Phase 3** (governed swarm, subscription brain,
uncensored fallback, local challenges). Phases 4 onward turn it from usable into
the Strix/ARTEX-grade product in the goal state.

---

## Cross-cutting principles (hold in every phase)

- **Subscription-first brain.** Reasoning stays on the Ultra plan; DeepSeek is
  touched only for steps Claude refuses.
- **Subscription policy and plan limits.** OAuth on a subscription is meant for
  ordinary individual Claude Code use, so this stays a **personal tool on your own
  login**; if it is ever shared or productized it must switch to API keys or
  per-user sign-in. A wide parallel swarm hits plan limits fast, so keep the number
  of subscription-backed Claude solvers small and let the cheap DeepSeek host carry
  the parallel breadth. Overflow to paid API or the Ultra credits is the fallback,
  not the plan.
- **Governed concurrency always.** No code path may start containers without going
  through the governor.
- **CTF-only scope.** No real-target scope/authorization/recording machinery.
- **Sandbox isolation is sacred.** Per-solver container, no host filesystem access,
  internal-network fetch blocked.
- **Git hygiene.** Commit as `deepan-alve`, named paths, no AI attribution.
- **Test the way it is used.** Real challenges, interleaved and stateful, not toy
  unit cases alone.
