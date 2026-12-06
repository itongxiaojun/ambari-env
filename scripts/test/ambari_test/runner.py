"""命令执行抽象。

真实执行用 ``SubprocessRunner``；单测与 ``--dry-run`` 用 ``RecordingRunner``。
所有编排代码只依赖 ``Runner`` 协议，因此不需要 docker 也能验证阶段顺序与命令内容。
"""

from __future__ import annotations

import shlex
import subprocess
import time
from dataclasses import dataclass, field
from typing import Iterable, Protocol, Sequence


@dataclass(frozen=True)
class CommandResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def raise_for_status(self, what: str = "") -> "CommandResult":
        if not self.ok:
            label = what or " ".join(self.argv[:3])
            raise CommandError(label, self)
        return self


class CommandError(RuntimeError):
    def __init__(self, what: str, result: CommandResult):
        self.result = result
        tail = (result.stderr or result.stdout).strip().splitlines()[-5:]
        super().__init__(
            f"{what} 失败（exit={result.returncode}）："
            + " | ".join(tail)
        )


class Runner(Protocol):
    def run(
        self,
        argv: Sequence[str],
        *,
        check: bool = False,
        input_text: str | None = None,
        timeout: float | None = None,
    ) -> CommandResult: ...


@dataclass
class SubprocessRunner:
    """真实执行；cwd 固定为调用方给出的目录。"""

    cwd: str | None = None
    echo: bool = False
    _log: list[CommandResult] = field(default_factory=list)

    def run(
        self,
        argv: Sequence[str],
        *,
        check: bool = False,
        input_text: str | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        argv = tuple(str(item) for item in argv)
        if self.echo:
            print("+ " + " ".join(shlex.quote(item) for item in argv), flush=True)
        started = time.monotonic()
        proc = subprocess.run(
            argv,
            cwd=self.cwd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        result = CommandResult(
            argv=argv,
            returncode=proc.returncode,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            duration_seconds=time.monotonic() - started,
        )
        self._log.append(result)
        if check:
            result.raise_for_status()
        return result

    @property
    def history(self) -> Iterable[CommandResult]:
        return tuple(self._log)


@dataclass
class RecordingRunner:
    """不执行任何命令，按规则返回结果。

    ``responses`` 是一个 (子串, (returncode, stdout, stderr)) 列表，
    先匹配者生效；都不匹配时返回 ``default``。
    """

    responses: list[tuple[str, tuple[int, str, str]]] = field(default_factory=list)
    default: tuple[int, str, str] = (0, "", "")
    calls: list[tuple[str, ...]] = field(default_factory=list)
    fail_on: set[str] = field(default_factory=set)

    def run(
        self,
        argv: Sequence[str],
        *,
        check: bool = False,
        input_text: str | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        argv = tuple(str(item) for item in argv)
        self.calls.append(argv)
        joined = " ".join(argv)
        for token in self.fail_on:
            if token in joined:
                result = CommandResult(argv, 1, "", f"recorded failure: {token}")
                if check:
                    result.raise_for_status()
                return result
        returncode, stdout, stderr = self.default
        for needle, payload in self.responses:
            if needle in joined:
                returncode, stdout, stderr = payload
                break
        result = CommandResult(argv, returncode, stdout, stderr, 0.0)
        if check:
            result.raise_for_status()
        return result

    def matches(self, needle: str) -> list[tuple[str, ...]]:
        return [call for call in self.calls if needle in " ".join(call)]

    def assert_ran(self, needle: str) -> None:
        if not self.matches(needle):
            raise AssertionError(f"没有执行包含 {needle!r} 的命令")
