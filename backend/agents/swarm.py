"""ChallengeSwarm — Parallel solvers racing on one challenge."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from backend import control as control_mod
from backend import handoff
from backend.agents.solver import Solver
from backend.control import Control
from backend.cost_tracker import CostTracker
from backend.ctfd import CTFdClient
from backend.message_bus import ChallengeMessageBus
from backend.models import DEFAULT_MODELS, model_id_from_spec, provider_from_spec
from backend.prompts import ChallengeMeta
from backend.solver_base import (
    CANCELLED,
    ENDED,
    ERROR,
    FLAG_FOUND,
    GAVE_UP,
    PAUSED,
    QUOTA_ERROR,
    REFUSAL,
    SWITCH,
    SolverProtocol,
    SolverResult,
)

if TYPE_CHECKING:
    from backend.config import Settings

logger = logging.getLogger(__name__)


# Quota fallback: map subscription-backed providers to API-backed equivalents
QUOTA_FALLBACK: dict[str, str] = {
    "claude-sdk/claude-opus-4-6": "bedrock/us.anthropic.claude-opus-4-6-v1",
    "codex/gpt-5.4": "azure/gpt-5.4",
    "codex/gpt-5.4-mini": "azure/gpt-5.4-mini",
    "codex/gpt-5.3-codex-spark": "zen/gpt-5.3-codex-spark",
}


def _quota_fallback_spec(model_spec: str) -> str | None:
    return QUOTA_FALLBACK.get(model_spec)


@dataclass
class ChallengeSwarm:
    """Parallel solvers racing on one challenge."""

    challenge_dir: str
    meta: ChallengeMeta
    ctfd: CTFdClient
    cost_tracker: CostTracker
    settings: Settings
    model_specs: list[str] = field(default_factory=lambda: list(DEFAULT_MODELS))
    no_submit: bool = False
    first_message: str = ""  # an operator message delivered to every solver at the start
    coordinator_inbox: asyncio.Queue | None = None

    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    solvers: dict[str, SolverProtocol] = field(default_factory=dict)
    controls: dict[str, Control] = field(default_factory=dict)
    findings: dict[str, str] = field(default_factory=dict)
    winner: SolverResult | None = None
    confirmed_flag: str | None = None
    _flag_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _submit_count: dict[str, int] = field(default_factory=dict)  # per-model wrong submission count
    _submitted_flags: set[str] = field(default_factory=set)  # dedup exact flags
    _last_submit_time: dict[str, float] = field(default_factory=dict)  # per-model last submit timestamp
    message_bus: ChallengeMessageBus = field(default_factory=ChallengeMessageBus)
    swarm_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def _create_solver(self, model_spec: str, sandbox=None):
        """Create the right solver type based on provider.

        - claude-sdk/* → ClaudeSolver (Claude Agent SDK, subscription-first)
        - codex/* → CodexSolver (Codex App Server, subscription-first)
        - bedrock/*, azure/*, zen/*, google/*, deepseek/* → Pydantic AI Solver (API)

        Pass `sandbox` to keep the same container when a model takes over mid-challenge.
        """
        provider = provider_from_spec(model_spec)

        def _submit_fn(flag): return self.try_submit_flag(flag, model_spec)
        _notify = self._make_notify_fn(model_spec)

        if provider == "claude-sdk":
            from backend.agents.claude_solver import ClaudeSolver
            return ClaudeSolver(
                model_spec=model_spec,
                challenge_dir=self.challenge_dir,
                meta=self.meta,
                ctfd=self.ctfd,
                cost_tracker=self.cost_tracker,
                settings=self.settings,
                cancel_event=self.cancel_event,
                no_submit=self.no_submit,
                submit_fn=_submit_fn,
                message_bus=self.message_bus,
                notify_coordinator=_notify,
                sandbox=sandbox,
            )

        if provider == "codex":
            from backend.agents.codex_solver import CodexSolver
            return CodexSolver(
                model_spec=model_spec,
                challenge_dir=self.challenge_dir,
                meta=self.meta,
                ctfd=self.ctfd,
                cost_tracker=self.cost_tracker,
                settings=self.settings,
                cancel_event=self.cancel_event,
                no_submit=self.no_submit,
                submit_fn=_submit_fn,
                message_bus=self.message_bus,
                notify_coordinator=_notify,
                sandbox=sandbox,
            )

        return self._create_pydantic_solver(model_spec, sandbox=sandbox,
                                            owns_sandbox=True if sandbox is not None else None)

    def _make_notify_fn(self, model_spec: str):
        """Create a callback that pushes solver messages to the coordinator inbox."""
        async def _notify(message: str) -> None:
            if self.coordinator_inbox:
                self.coordinator_inbox.put_nowait(
                    f"[{self.meta.name}/{model_spec}] {message}"
                )
        return _notify

    def _create_pydantic_solver(self, model_spec: str, sandbox=None, owns_sandbox: bool | None = None) -> Solver:
        """Create a Pydantic AI solver. Pass sandbox to reuse an existing container (quota fallback)."""
        solver = Solver(
            model_spec=model_spec,
            challenge_dir=self.challenge_dir,
            meta=self.meta,
            ctfd=self.ctfd,
            cost_tracker=self.cost_tracker,
            settings=self.settings,
            cancel_event=self.cancel_event,
            sandbox=sandbox,
            owns_sandbox=owns_sandbox,
        )
        solver.deps.message_bus = self.message_bus
        solver.deps.model_spec = model_spec
        solver.deps.no_submit = self.no_submit
        solver.deps.submit_fn = lambda flag: self.try_submit_flag(flag, model_spec)
        solver.deps.notify_coordinator = self._make_notify_fn(model_spec)
        return solver

    def _gather_sibling_insights(self, exclude_model: str) -> str:
        parts: list[str] = []
        for model, finding in self.findings.items():
            if model != exclude_model and finding:
                parts.append(f"[{model}]: {finding}")
        return "\n\n".join(parts) if parts else "No sibling insights available yet."

    # Escalating cooldowns after incorrect submissions (per model)
    SUBMISSION_COOLDOWNS = [0, 30, 120, 300, 600]  # 0s, 30s, 2min, 5min, 10min

    async def try_submit_flag(self, flag: str, model_spec: str) -> tuple[str, bool]:
        """Cooldown-gated, deduplicated flag submission. Returns (display, is_confirmed)."""
        async with self._flag_lock:
            if self.confirmed_flag:
                return f"ALREADY SOLVED — flag already confirmed: {self.confirmed_flag}", True

            normalized = flag.strip()

            # Dedup exact flags across all models
            if normalized in self._submitted_flags:
                return "INCORRECT — already tried this exact flag.", False

            # Escalating cooldown after incorrect submissions
            wrong_count = self._submit_count.get(model_spec, 0)
            cooldown_idx = min(wrong_count, len(self.SUBMISSION_COOLDOWNS) - 1)
            cooldown = self.SUBMISSION_COOLDOWNS[cooldown_idx]
            if cooldown > 0:
                last_time = self._last_submit_time.get(model_spec, 0)
                elapsed = time.monotonic() - last_time
                if elapsed < cooldown:
                    remaining = int(cooldown - elapsed)
                    return (
                        f"COOLDOWN — wait {remaining}s before submitting again. "
                        f"You have {wrong_count} incorrect submissions. "
                        "Use this time to do deeper analysis and verify your flag.",
                        False,
                    )

            self._submitted_flags.add(normalized)

            from backend.tools.core import do_submit_flag
            display, is_confirmed = await do_submit_flag(self.ctfd, self.meta.name, flag)
            if is_confirmed:
                self.confirmed_flag = normalized
            else:
                self._submit_count[model_spec] = wrong_count + 1
                self._last_submit_time[model_spec] = time.monotonic()
            return display, is_confirmed

    def _can_run(self, spec: str) -> str:
        """Why `spec` cannot be a model here, or '' when it can. Used by the model switch."""
        provider = provider_from_spec(spec)
        known = ("claude-sdk", "codex", "deepseek", "bedrock", "azure", "zen", "google")
        if provider not in known:
            return f"Unknown model: {spec}"
        if provider == "deepseek" and not getattr(self.settings, "deepseek_api_key", ""):
            return "DeepSeek has no API key in .env, so it cannot be used."
        return ""

    async def _hand_over(self, old, model_spec: str, target: str, why: str):
        """Give the challenge to another model on the same container, with notes on the work so far.

        The operator picks the model (why='operator'), a model asks for a teammate
        (why='model'), or it follows a refusal or quota wall. The person's control line
        moves to the new solver, so they keep steering the same job.
        """
        control = getattr(old, "control", None)
        old_trace, old_spec = old.tracer.path, getattr(old, "model_spec", model_spec)
        old.tracer.event("handoff", to=target, reason=why)
        existing_sandbox = old.sandbox
        old.sandbox = None  # keep the container alive for the next model
        await old.stop()

        new = self._create_solver(target, sandbox=existing_sandbox)
        if hasattr(new, "hand_task"):
            new.hand_task(handoff.brief(old_trace, same_container=True))
        self.solvers[model_spec] = new
        if control:
            control.switch_to = ""
            control.attach(new)
        self.controls[model_spec] = getattr(new, "control", None)
        new.tracer.event("swarm", id=self.swarm_id, takes_over=old_spec, reason=why,
                         continues=Path(old_trace).stem)
        await new.start()
        logger.info(f"[{self.meta.name}] {old_spec} handed to {target} ({why})")
        return new

    async def _run_solver(self, model_spec: str) -> SolverResult | None:
        await control_mod.open_line()
        solver = self._create_solver(model_spec)
        self.solvers[model_spec] = solver
        control = Control(can_run=self._can_run)
        control.attach(solver)
        self.controls[model_spec] = control
        if self.first_message:
            control.say(self.first_message)
        solver.tracer.event("swarm", id=self.swarm_id)

        try:
            result, final_solver = await self._run_solver_loop(solver, model_spec)
            solver = final_solver
            return result
        except Exception as e:
            logger.error(f"[{self.meta.name}/{model_spec}] Fatal: {e}", exc_info=True)
            return None
        finally:
            # A handoff swaps the solver. If the task is cancelled after that, `solver`
            # is still the old one, and the replacement would keep its container.
            final = self.solvers.get(model_spec, solver)
            ctrl = getattr(final, "control", None)
            if ctrl:
                ctrl.detach()
            await final.stop()

    async def _run_solver_loop(self, solver, model_spec: str) -> tuple[SolverResult, SolverProtocol]:
        """Inner loop: start → run → bump/pause/switch → run → ..."""
        bump_count = 0
        consecutive_errors = 0
        result = SolverResult(
            flag=None, status=CANCELLED, findings_summary="",
            step_count=0, cost_usd=0.0, log_path="",
        )
        await solver.start()
        fallback_spec = getattr(self.settings, "refusal_fallback_spec", "") or ""

        while not self.cancel_event.is_set():
            control = getattr(solver, "control", None)
            # The operator may have paused, switched or ended the agent between turns.
            if control:
                reason = control.stop_reason()
                if reason == "ended":
                    break
                if reason == "switch":
                    solver = await self._hand_over(solver, model_spec, control.switch_to, "operator")
                    continue
                if reason == "paused":
                    solver.tracer.event("wait_operator")
                    await control.sleep(self.cancel_event)
                    continue

            result = await solver.run_until_done_or_gave_up()

            # Only broadcast useful findings — skip errors and broken solvers
            if (result.status not in (ERROR, QUOTA_ERROR)
                    and not (result.step_count == 0 and result.cost_usd == 0)
                    and result.findings_summary
                    and not result.findings_summary.startswith(("Error:", "Turn failed:"))):
                self.findings[model_spec] = result.findings_summary
                solver.tracer.event("finding", text=result.findings_summary[:500])
                await self.message_bus.post(model_spec, result.findings_summary[:500])

            if result.status == FLAG_FOUND:
                self.cancel_event.set()
                self.winner = result
                try:
                    from backend.knowledge import record_solve_from_trace
                    record_solve_from_trace(
                        self.meta.name, self.meta.category, model_spec,
                        result.flag, result.log_path, result.findings_summary,
                    )
                except Exception:
                    pass
                try:
                    from backend.writeup import write_solve
                    write_solve(self.meta, result)
                except Exception:
                    pass
                logger.info(
                    f"[{self.meta.name}] Flag found by {model_spec}: {result.flag}"
                )
                return result, solver

            if result.status in (CANCELLED, ENDED):
                break

            # The operator paused this agent during the turn: wait for them.
            if result.status == PAUSED:
                if control:
                    await control.sleep(self.cancel_event)
                continue

            # Switch model: the operator picked one, or the model asked for a teammate
            # (a step it will not do goes to the uncensored specialist). Same container.
            if result.status == SWITCH:
                target = (control.switch_to if control else "") or getattr(solver, "handoff_to", "") or fallback_spec
                if target and not self._can_run(target):
                    solver = await self._hand_over(solver, model_spec, target,
                                                   "operator" if control and control.switch_to else "model")
                    continue
                result.status = GAVE_UP  # nowhere to hand to, carry on

            # Refusal: hand the context to the uncensored fallback on the same
            # container, so the step the model declined still gets done.
            if result.status == REFUSAL:
                if fallback_spec and not self._can_run(fallback_spec):
                    solver = await self._hand_over(solver, model_spec, fallback_spec, "refusal")
                    continue
                result.status = GAVE_UP  # no fallback configured, bump instead

            # Quota exhaustion: fall back to the API-backed equivalent.
            if result.status == QUOTA_ERROR:
                quota_spec = _quota_fallback_spec(model_spec)
                if quota_spec:
                    solver = await self._hand_over(solver, model_spec, quota_spec, "quota")
                    continue
                break  # no fallback available, treat as error

            if result.status in (GAVE_UP, ERROR):
                if result.step_count == 0 and result.cost_usd == 0:
                    logger.warning(
                        f"[{self.meta.name}/{model_spec}] Broken (0 steps, $0) — not bumping"
                    )
                    break

                # Track consecutive errors — stop after 3 in a row
                if result.status == ERROR:
                    consecutive_errors += 1
                    if consecutive_errors >= 3:
                        logger.warning(
                            f"[{self.meta.name}/{model_spec}] {consecutive_errors} consecutive errors — giving up"
                        )
                        break
                else:
                    consecutive_errors = 0

                bump_count += 1
                # Cooldown between bumps. The operator can cut it short ("go now"),
                # or pause, switch or message the agent during it.
                cooldown = min(bump_count * 30, 300)
                solver.tracer.event("wait", until=time.time() + cooldown, tries=bump_count)
                if control:
                    await control.sleep(self.cancel_event, cooldown)
                    if self.cancel_event.is_set():
                        break
                    if control.stop_reason():
                        continue  # handled at the top of the loop
                else:
                    try:
                        await asyncio.wait_for(self.cancel_event.wait(), timeout=cooldown)
                        break  # cancelled during cooldown
                    except TimeoutError:
                        pass  # cooldown elapsed, proceed with bump
                insights = self._gather_sibling_insights(model_spec)
                solver.bump(insights)
                logger.info(
                    f"[{self.meta.name}/{model_spec}] Bumped ({bump_count}), resuming"
                )
                continue

        return result, solver

    async def run(self) -> SolverResult | None:
        """Run all solvers in parallel. Returns the winner's result or None."""
        tasks = [
            asyncio.create_task(self._run_solver(spec), name=f"solver-{spec}")
            for spec in self.model_specs
        ]

        try:
            while tasks:
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

                for task in done:
                    try:
                        result = task.result()
                    except Exception:
                        continue
                    if result and result.status == FLAG_FOUND:
                        self.cancel_event.set()
                        for p in pending:
                            p.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)
                        return result

                tasks = list(pending)

            self.cancel_event.set()
            return self.winner
        except Exception as e:
            logger.error(f"[{self.meta.name}] Swarm error: {e}", exc_info=True)
            self.cancel_event.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            return None

    def kill(self) -> None:
        """Cancel all agents for this challenge."""
        self.cancel_event.set()

    def get_status(self) -> dict:
        """Get per-agent progress and findings."""
        return {
            "challenge": self.meta.name,
            "cancelled": self.cancel_event.is_set(),
            "winner": self.winner.flag if self.winner else None,
            "agents": {
                spec: {
                    "findings": self.findings.get(spec, ""),
                    "status": "running" if spec in self.solvers and not self.cancel_event.is_set()
                             else ("won" if self.winner and self.winner.flag else "finished"),
                }
                for spec in self.model_specs
            },
        }
