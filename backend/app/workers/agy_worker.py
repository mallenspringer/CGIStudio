"""Subscription-backed Antigravity CLI (agy v1.6.4) worker with deterministic mock mode."""

from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class AgyRunResult:
    succeeded: bool
    exit_code: int
    output_text: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    conversation_id: str | None = None
    error: str | None = None


class AgyWorker:
    """Runs headless prompts through `agy -p --output-format stream-json` (never API keys)."""

    def __init__(
        self,
        agy_exe: str,
        kit_root: Path,
        mock_mode: bool = False,
        extra_dirs: list[Path] | None = None,
    ) -> None:
        self.agy_exe = agy_exe
        self.kit_root = Path(kit_root)
        self.mock_mode = mock_mode
        self.extra_dirs = [Path(d) for d in (extra_dirs or [])]

    def build_command(
        self,
        prompt: str,
        conversation_id: str | None = None,
        timeout_sec: int = 600,
        unattended: bool = False,
    ) -> list[str]:
        cmd = [
            self.agy_exe,
            "--add-dir",
            str(self.kit_root),
        ]
        for extra in self.extra_dirs:
            if extra.exists() and extra.resolve() != self.kit_root.resolve():
                cmd.extend(["--add-dir", str(extra)])
        cmd.extend(
            [
                "-p",
                prompt,
                "--output-format",
                "stream-json",
                "--mode",
                "accept-edits",
                "--print-timeout",
                f"{timeout_sec}s",
            ]
        )
        if unattended:
            cmd.append("--dangerously-skip-permissions")
        if conversation_id:
            cmd.extend(["--conversation", conversation_id])
        return cmd

    def run_prompt(
        self,
        prompt: str,
        project_root: Path,
        log_cb: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        conversation_id: str | None = None,
        timeout_sec: int = 600,
        unattended: bool = False,
    ) -> AgyRunResult:
        def emit(line: str) -> None:
            if log_cb is not None:
                log_cb(line)

        if self.mock_mode:
            mock_event = {
                "type": "result",
                "status": "ok",
                "conversation_id": conversation_id or "mock_conv_001",
                "text": "MOCK_OK",
            }
            emit(json.dumps(mock_event))
            return AgyRunResult(
                succeeded=True,
                exit_code=0,
                output_text="MOCK_OK",
                events=[mock_event],
                conversation_id=mock_event["conversation_id"],
            )

        cmd = self.build_command(
            prompt=prompt,
            conversation_id=conversation_id,
            timeout_sec=timeout_sec,
            unattended=unattended,
        )

        proc = subprocess.Popen(
            cmd,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(project_root),
        )
        assert proc.stdout is not None

        events: list[dict[str, Any]] = []
        text_chunks: list[str] = []
        resolved_conv_id = conversation_id

        for raw_line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return AgyRunResult(
                    succeeded=False,
                    exit_code=-1,
                    events=events,
                    conversation_id=resolved_conv_id,
                    error="agy job canceled.",
                )

            line = raw_line.rstrip("\r\n")
            emit(line)
            if not line.strip():
                continue

            try:
                evt = json.loads(line)
                if isinstance(evt, dict):
                    events.append(evt)
                    if not resolved_conv_id and isinstance(evt.get("conversation_id"), str):
                        resolved_conv_id = evt["conversation_id"]
                    if isinstance(evt.get("text"), str):
                        text_chunks.append(evt["text"])
                    elif isinstance(evt.get("result"), str):
                        text_chunks.append(evt["result"])
            except json.JSONDecodeError:
                text_chunks.append(line)

        exit_code = proc.wait()
        output_text = "\n".join(text_chunks).strip()
        if exit_code != 0:
            return AgyRunResult(
                succeeded=False,
                exit_code=exit_code,
                output_text=output_text,
                events=events,
                conversation_id=resolved_conv_id,
                error=f"agy exited with code {exit_code}.",
            )

        return AgyRunResult(
            succeeded=True,
            exit_code=0,
            output_text=output_text,
            events=events,
            conversation_id=resolved_conv_id,
        )
