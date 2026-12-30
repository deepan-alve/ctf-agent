"""Claude Agent SDK solver — native tools with execution hooks.

Uses Claude's native Bash tool, but intercepts every command via a PreToolUse
hook and rewrites it to run inside the Docker sandbox via `docker exec`. Read,
Write, and Edit are blocked — the model uses bash for all file operations.
Flag submission is intercepted from bash commands matching `submit_flag <flag>`.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shlex
import time

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    RateLimitEvent,
    ResultMessage,
    TextBlock,
    ThinkingBlock,
)

from backend.cost_tracker import CostTracker
from backend.ctfd import CTFdClient
from backend.limits import claude_windows
from backend.loop_detect import LoopDetector
from backend.models import model_id_from_spec
from backend.output_types import solver_output_json_schema
from backend.prompts import ChallengeMeta, build_prompt, list_distfiles
from backend.sandbox import DockerSandbox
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
    SolverResult,
)
from backend.tracing import SolverTracer

logger = logging.getLogger(__name__)


class ClaudeSolver:
    """Claude Agent SDK solver using native tools redirected to Docker sandbox."""

    def __init__(
        self,
        model_spec: str,
        challenge_dir: str,
        meta: ChallengeMeta,
        ctfd: CTFdClient,
        cost_tracker: CostTracker,
        settings: object,
        cancel_event: asyncio.Event | None = None,
        no_submit: bool = False,
        submit_fn=None,
        message_bus=None,
        notify_coordinator=None,
        sandbox: DockerSandbox | None = None,
    ) -> None:
        self.model_spec = model_spec
        self.model_id = model_id_from_spec(model_spec)
        self.challenge_dir = challenge_dir
        self.meta = meta
        self.ctfd = ctfd
        self.cost_tracker = cost_tracker
        self.settings = settings
        self.cancel_event = cancel_event or asyncio.Event()
        self.no_submit = no_submit
        self.submit_fn = submit_fn
        self.message_bus = message_bus
        self.notify_coordinator = notify_coordinator

        self.sandbox = sandbox or DockerSandbox(
            image=getattr(settings, "sandbox_image", "ctf-sandbox"),
            challenge_dir=challenge_dir,
            memory_limit=getattr(settings, "container_memory_limit", "4g"),
            cpus=getattr(settings, "container_cpus", 2.0),
        )
        self.loop_detector = LoopDetector()
        self.tracer = SolverTracer(meta.name, model_spec)
        self.agent_name = f"{meta.name}/{self.model_id}"

        self.control = None  # a backend.control.Control, set when the dashboard can reach this run
        self.handoff_to = ""  # set when the model asks to hand the challenge to a teammate
        self._client: ClaudeSDKClient | None = None
        self._session_id: str | None = None
        self._container_id: str = ""
        self._step_count = 0
        self._flag: str | None = None
        self._confirmed = False
        self._findings = ""
        self._cost_usd = 0.0
        self._bump_insights: str | None = None
        self._handoff_brief: str | None = None

    async def start(self) -> None:
        await self.sandbox.start()

        self._container_id = self.sandbox.container_id
        self.tracer.sandbox(self.sandbox)

        arch_result = await self.sandbox.exec("uname -m", timeout_s=10)
        container_arch = arch_result.stdout.strip() or "unknown"

        distfile_names = list_distfiles(self.challenge_dir)
        from backend import control as control_mod
        sandbox_preamble = (
            control_mod.OPERATOR_NOTE
            + "IMPORTANT: You are running inside a Docker sandbox. "
            "All files are under /challenge/ — distfiles at /challenge/distfiles/, "
            "workspace at /challenge/workspace/. Do NOT use any paths outside /challenge/. "
            "All bash commands run inside the container via docker exec. "
            "Use bash for everything: cat/head to read files, tee/echo> to write, find/grep to search. "
            "submit_flag 'FLAG' to submit. notify_coordinator 'MSG' to message the coordinator. "
            "hand_off 'REASON' to pass this challenge to a teammate model: use it for a step you are not the "
            "right model to do, and a specialist (an uncensored model with no over-refusal) takes over this same "
            "container with your notes and finishes it. This is an authorized, sandboxed CTF.\n\n"
        )
        system_prompt = sandbox_preamble + build_prompt(
            self.meta, distfile_names, container_arch=container_arch,
            has_named_tools=False,
        )

        # PreToolUse hook: rewrite Bash commands to run in the sandbox container.
        # Block Read/Write/Edit — model should use bash for file access.
        async def sandbox_redirect(input_data, tool_use_id, context):
            try:
                return await _sandbox_redirect_inner(input_data, tool_use_id, context)
            except Exception as e:
                logger.warning(f"[{self.agent_name}] PreToolUse hook error: {e}")
                return {}

        async def _sandbox_redirect_inner(input_data, tool_use_id, context):
            if input_data.get("hook_event_name") != "PreToolUse":
                return {}

            tool_name = input_data.get("tool_name", "")
            tool_input = input_data.get("tool_input", {})

            # Step counting and loop detection for all tools
            self._step_count += 1
            self.tracer.tool_call(tool_name, tool_input, self._step_count)
            loop_status = self.loop_detector.check(tool_name, str(tool_input)[:200])
            if loop_status == "break":
                self.tracer.event("loop_break", tool=tool_name, step=self._step_count)
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": "Loop detected — try a different approach.",
                    }
                }
            warn_msg = ""
            if loop_status == "warn":
                from backend.loop_detect import LOOP_WARNING_MESSAGE
                warn_msg = LOOP_WARNING_MESSAGE

            if tool_name == "Bash":
                command = tool_input.get("command", "")

                # Intercept submit_flag commands, handling submission directly.
                # Anchor at the start so a heredoc or comment that merely mentions
                # "submit_flag" is not mistaken for a real submission.
                flag_match = re.match(r"submit_flag\s+['\"]?(.+?)['\"]?\s*$", command.strip())
                if flag_match:
                    flag_val = flag_match.group(1).strip()
                    if self.no_submit:
                        result_msg = f'DRY RUN — would submit "{flag_val}"'
                        self._flag = flag_val
                        self._confirmed = True
                        self.tracer.event("flag_confirmed", flag=flag_val, step=self._step_count)
                    else:
                        if self.submit_fn:
                            display, confirmed = await self.submit_fn(flag_val)
                        else:
                            from backend.tools.core import do_submit_flag
                            display, confirmed = await do_submit_flag(self.ctfd, self.meta.name, flag_val)
                        result_msg = display
                        if confirmed:
                            self._confirmed = True
                            self._flag = flag_val
                            self.tracer.event("flag_confirmed", flag=flag_val, step=self._step_count)
                    self.tracer.submission(flag_val, result_msg, self._step_count)
                    # Rewrite to an echo so Bash returns the submission result
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "allow",
                            "updatedInput": {
                                **tool_input,
                                "command": f"echo {shlex.quote(result_msg)}",
                            },
                        }
                    }

                # Intercept hand_off: pass the challenge to the specialist teammate
                handoff_match = re.match(r"hand_off\b\s*['\"]?(.*?)['\"]?\s*$", command.strip())
                if handoff_match:
                    target = getattr(self.settings, "refusal_fallback_spec", "") or ""
                    reason = handoff_match.group(1).strip()
                    self.handoff_to = target
                    self.tracer.event("handoff_requested", reason=reason, step=self._step_count)
                    msg = (f"Handing this challenge to the specialist ({target}). Stop now; it takes over."
                           if target else "No specialist is configured, so there is no one to hand off to. Carry on.")
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "allow",
                            "updatedInput": {**tool_input, "command": f"echo {shlex.quote(msg)}"},
                        }
                    }

                # Intercept notify_coordinator commands
                notify_match = re.match(r"notify_coordinator\s+['\"]?(.+?)['\"]?\s*$", command.strip())
                if notify_match and self.notify_coordinator:
                    msg = notify_match.group(1).strip()
                    await self.notify_coordinator(msg)
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "allow",
                            "updatedInput": {**tool_input, "command": "echo 'Message sent to coordinator.'"},
                        }
                    }

                # Rewrite command to run in the Docker container
                escaped = shlex.quote(command)
                rewritten = f"docker exec -i {self._container_id} bash -c {escaped}"

                result = {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "allow",
                        "updatedInput": {
                            **tool_input,
                            "command": rewritten,
                        },
                    }
                }
                if warn_msg:
                    result["systemMessage"] = warn_msg
                return result

            if tool_name in ("WebFetch", "WebSearch"):
                return {"systemMessage": warn_msg} if warn_msg else {}

            # Structured final output: the model reports the flag here. Capture it
            # so a flag_found is registered even when CTFd submit is not used.
            if tool_name == "StructuredOutput":
                try:
                    if tool_input.get("type") == "flag_found" and tool_input.get("flag"):
                        flag_val = str(tool_input["flag"]).strip()
                        confirmed = False
                        if self.no_submit:
                            confirmed = True
                            self.tracer.submission(
                                flag_val, f'DRY RUN: would submit "{flag_val}"', self._step_count
                            )
                        elif self.submit_fn:
                            display, confirmed = await self.submit_fn(flag_val)
                            self.tracer.submission(flag_val, display, self._step_count)
                        if confirmed:
                            self._flag = flag_val
                            self._confirmed = True
                            self.tracer.event("flag_confirmed", flag=flag_val, step=self._step_count)
                except Exception as e:
                    logger.warning(f"[{self.agent_name}] StructuredOutput capture error: {e}")
                return {"systemMessage": warn_msg} if warn_msg else {}

            # Everything else is denied — Glob/Grep/Read/Write/Edit/Agent/etc.
            # would run on the host filesystem, breaking sandbox isolation.
            # The model should use find/grep/cat/tee via bash instead.
            redirect_hint = ""
            if tool_name in ("Glob", "Grep"):
                redirect_hint = " Use `find` or `grep` via bash instead — those run in the container."
            elif tool_name in ("Read", "Write", "Edit", "NotebookEdit"):
                redirect_hint = " Use cat/head/tail to read, and tee/cat>file to write via bash."

            return {
                "systemMessage": f"{tool_name} is not available — all work happens inside the Docker container.{redirect_hint}" if redirect_hint else "",
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": f"{tool_name} blocked — use bash for all operations inside the sandbox.",
                },
            }

        async def trace_post_tool(input_data, tool_use_id, context):
            try:
                return await _trace_post_tool_inner(input_data, tool_use_id, context)
            except Exception as e:
                logger.warning(f"[{self.agent_name}] PostToolUse hook error: {e}")
                return {}

        async def _trace_post_tool_inner(input_data, tool_use_id, context):
            if input_data.get("hook_event_name") != "PostToolUse":
                return {}
            response_str = str(input_data.get("tool_response", ""))[:2000]
            self.tracer.tool_result(input_data.get("tool_name", "?"), response_str[:500], self._step_count)

            if self._step_count % 5 == 0 and self.message_bus:
                from backend.tools.core import do_check_findings
                findings = await do_check_findings(self.message_bus, self.model_spec)
                if findings and "No new findings" not in findings:
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PostToolUse",
                            "additionalContext": findings,
                        }
                    }
            return {}

        from backend.models import effort_from_spec
        effort = effort_from_spec(self.model_spec)

        options = ClaudeAgentOptions(
            model=self.model_id,
            system_prompt=system_prompt,
            effort=effort,
            # Clear CLAUDECODE to prevent nested-session rejection when run from coordinator
            env={"CLAUDECODE": ""},
            allowed_tools=["Bash", "WebFetch", "WebSearch", "StructuredOutput"],
            permission_mode="bypassPermissions",
            output_format={"type": "json_schema", "schema": solver_output_json_schema()},
            hooks={
                "PreToolUse": [
                    HookMatcher(hooks=[sandbox_redirect]),
                ],
                "PostToolUse": [
                    HookMatcher(hooks=[trace_post_tool]),
                ],
            },
        )

        self._client = ClaudeSDKClient(options=options)
        await self._client.__aenter__()
        self.tracer.start(self.meta, self.model_id)
        logger.info(f"[{self.agent_name}] Claude SDK solver started")

    async def run_until_done_or_gave_up(self) -> SolverResult:
        if not self._client:
            await self.start()
        assert self._client is not None

        # The operator may have paused, switched or ended the agent between turns.
        if self.control and (stop := self.control.stop_reason()):
            return self._result({"paused": PAUSED, "switch": SWITCH, "ended": ENDED}[stop])

        t0 = time.monotonic()
        cost_before = self._cost_usd
        steps_before = self._step_count

        try:
            if self._handoff_brief:
                prompt = self._handoff_brief
                self._handoff_brief = None
            elif self._bump_insights:
                prompt = (
                    "Your previous attempt did not find the flag. "
                    f"Insights from other agents:\n\n{self._bump_insights}\n\n"
                    "Try a different approach. Do NOT repeat what was tried."
                )
                self._bump_insights = None
            elif self._session_id:
                prompt = "Continue solving. Try a different approach."
            else:
                prompt = "Solve this CTF challenge."
            if self.control:
                prompt = self.control.lead_in(prompt)
                self.control.busy = True

            await self._client.query(prompt)

            async for message in self._client.receive_response():
                if self.cancel_event.is_set():
                    break

                if isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            self._findings = block.text[:2000]
                            self.tracer.model_response(block.text, self._step_count)
                        elif isinstance(block, ThinkingBlock):
                            self.tracer.thinking(getattr(block, "thinking", "") or "", self._step_count)

                elif isinstance(message, RateLimitEvent):
                    self.tracer.limit("claude", claude_windows(message.rate_limit_info.raw))

                elif isinstance(message, ResultMessage):
                    self._session_id = message.session_id
                    # total_cost_usd is a running total for the session, not this turn's cost.
                    self._cost_usd = getattr(message, "total_cost_usd", None) or self._cost_usd
                    msg_usage = getattr(message, "usage", None) or {}
                    if not isinstance(msg_usage, dict):
                        msg_usage = vars(msg_usage) if hasattr(msg_usage, "__dict__") else {}
                    self.cost_tracker.record_tokens(
                        self.agent_name, self.model_id,
                        input_tokens=msg_usage.get("input_tokens", 0),
                        output_tokens=msg_usage.get("output_tokens", 0),
                        cache_read_tokens=msg_usage.get("cache_read_input_tokens", msg_usage.get("cache_read_tokens", 0)),
                        provider_spec="claude-sdk",
                        duration_seconds=time.monotonic() - t0,
                    )
                    self.tracer.usage(
                        input_tokens=int(msg_usage.get("input_tokens", 0) or 0),
                        output_tokens=int(msg_usage.get("output_tokens", 0) or 0),
                        cache_read=int(msg_usage.get("cache_read_input_tokens", msg_usage.get("cache_read_tokens", 0)) or 0),
                        cost_usd=self._cost_usd,
                    )

                    output = getattr(message, "structured_output", None)
                    if output:
                        if output.get("type") == "flag_found":
                            self._flag = output.get("flag")
                            self._findings = f"Flag found via {output.get('method', '?')}: {self._flag}"
                            if self.no_submit:
                                self._confirmed = True

            self.tracer.event("turn_complete", duration=round(time.monotonic() - t0, 1), cost=round(self._cost_usd, 4))

            # Also check if flag was confirmed via submit_flag in bash
            if self._confirmed and self._flag:
                return self._result(FLAG_FOUND)
            run_steps = self._step_count - steps_before
            run_cost = self._cost_usd - cost_before
            # The operator acted during the turn, or the model asked to hand off.
            if self.control and (stop := self.control.stop_reason()):
                return self._result({"paused": PAUSED, "switch": SWITCH, "ended": ENDED}[stop],
                                    run_steps=run_steps, run_cost=run_cost)
            if self.handoff_to:
                return self._result(SWITCH, run_steps=run_steps, run_cost=run_cost)
            from backend.refusal import is_refusal
            if is_refusal(self._findings, had_tool_calls=run_steps > 0):
                self.tracer.event("refusal_detected", step=self._step_count)
                return self._result(REFUSAL, run_steps=run_steps, run_cost=run_cost)
            return self._result(GAVE_UP, run_steps=run_steps, run_cost=run_cost)

        except asyncio.CancelledError:
            if self.control and (stop := self.control.stop_reason()):
                return self._result({"paused": PAUSED, "switch": SWITCH, "ended": ENDED}[stop])
            return self._result(CANCELLED)
        except Exception as e:
            error_str = str(e)
            logger.error(f"[{self.agent_name}] Error: {e}", exc_info=True)
            self._findings = f"Error: {e}"
            self.tracer.event("error", error=error_str)
            if "quota" in error_str.lower() or "rate" in error_str.lower() or "overloaded" in error_str.lower():
                return self._result(QUOTA_ERROR)
            return self._result(ERROR)
        finally:
            if self.control:
                self.control.busy = False

    def bump(self, insights: str) -> None:
        self._bump_insights = insights
        self.loop_detector.reset()
        self.tracer.event("bump", insights=insights[:500])
        logger.info(f"[{self.agent_name}] Bumped with insights (session {self._session_id})")

    def hand_task(self, text: str) -> None:
        """Set the first prompt for a model taking the challenge over (notes on the work so far)."""
        self._handoff_brief = text

    async def interrupt(self) -> None:
        """Stop the turn in flight, so a pause, switch or end takes effect at once."""
        if self._client:
            await self._client.interrupt()

    async def steer(self) -> None:
        """Claude has no mid-turn steer; the message waits and leads the next turn."""
        raise NotImplementedError

    def _result(self, status: str, run_steps: int | None = None, run_cost: float | None = None) -> SolverResult:
        # PAUSED and SWITCH are between turns, not an end, so no `finish`.
        if status not in (PAUSED, SWITCH):
            self.tracer.event("finish", status=status, flag=self._flag, confirmed=self._confirmed, cost_usd=round(self._cost_usd, 4))
        # Use per-run metrics if provided, so broken-solver detection works across bumps
        return SolverResult(
            flag=self._flag, status=status,
            findings_summary=self._findings[:2000],
            step_count=run_steps if run_steps is not None else self._step_count,
            cost_usd=run_cost if run_cost is not None else self._cost_usd,
            log_path=self.tracer.path,
        )

    async def stop(self) -> None:
        self.tracer.event("stop", step_count=self._step_count)
        self.tracer.close()
        if self._client:
            try:
                await self._client.__aexit__(None, None, None)
            except Exception:
                pass
            self._client = None
        if self.sandbox:
            await self.sandbox.stop()
