"""证据存储：plan.json / state.json / events.jsonl。

格式对齐 ambari-deploy 的状态目录（见 analysis 里对 community 镜像的拆解），
目的不是兼容它，而是让「测试跑没跑、跑到哪、为什么失败」可被机器读取。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class PhaseRecord:
    name: str
    status: str = "pending"
    attempt: int = 0
    started_at: str | None = None
    completed_at: str | None = None
    exit_status: int | None = None
    duration_seconds: float | None = None
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "attempt": self.attempt,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "exit_status": self.exit_status,
            "duration_seconds": self.duration_seconds,
            "detail": self.detail,
        }


@dataclass
class StateStore:
    """管理一次部署的证据目录。"""

    root: Path
    deployment_id: str
    phases: list[PhaseRecord] = field(default_factory=list)
    run_id: str = ""

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.run_id:
            self.run_id = f"run-{int(time.time())}-{os.getpid()}"
        self._events_path = self.root / "events.jsonl"
        self._state_path = self.root / "state.json"
        self._plan_path = self.root / "plan.json"

    # ------------------------------------------------------------------ 事件
    def event(self, event: str, **fields) -> dict:
        record = {
            "schema_version": SCHEMA_VERSION,
            "recorded_at": utc_now(),
            "run_id": self.run_id,
            "deployment_id": self.deployment_id,
            "event": event,
        }
        record.update(fields)
        with self._events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    # ------------------------------------------------------------------ 计划
    def write_plan(self, spec_dict: dict, phase_names: tuple[str, ...]) -> Path:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.run_id,
            "deployment_id": self.deployment_id,
            "created_at": utc_now(),
            "spec": spec_dict,
            "phases": list(phase_names),
        }
        self._plan_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        self.phases = [PhaseRecord(name=name) for name in phase_names]
        self.event("plan.created", phases=list(phase_names))
        return self._plan_path

    # ------------------------------------------------------------------ 阶段
    def phase(self, name: str) -> PhaseRecord:
        for record in self.phases:
            if record.name == name:
                return record
        record = PhaseRecord(name=name)
        self.phases.append(record)
        return record

    def phase_started(self, name: str) -> PhaseRecord:
        record = self.phase(name)
        record.status = "running"
        record.attempt += 1
        record.started_at = utc_now()
        self.event("phase.started", phase=name, attempt=record.attempt, status="running")
        self.save()
        return record

    def phase_completed(self, name: str, detail: str = "") -> PhaseRecord:
        record = self.phase(name)
        record.status = "completed"
        record.completed_at = utc_now()
        record.exit_status = 0
        record.detail = detail
        if record.started_at:
            record.duration_seconds = _seconds_between(record.started_at, record.completed_at)
        self.event(
            "phase.completed",
            phase=name,
            attempt=record.attempt,
            status="completed",
            duration_seconds=record.duration_seconds,
            detail=detail,
        )
        self.save()
        return record

    def phase_failed(self, name: str, detail: str) -> PhaseRecord:
        record = self.phase(name)
        record.status = "failed"
        record.completed_at = utc_now()
        record.exit_status = 1
        record.detail = detail
        if record.started_at:
            record.duration_seconds = _seconds_between(record.started_at, record.completed_at)
        self.event(
            "phase.failed",
            phase=name,
            attempt=record.attempt,
            status="failed",
            error=detail,
            duration_seconds=record.duration_seconds,
        )
        self.save()
        return record

    # ------------------------------------------------------------------ 汇总
    def snapshot(self, status: str | None = None) -> dict:
        phases = [record.to_dict() for record in self.phases]
        if status is None:
            if any(record["status"] == "failed" for record in phases):
                status = "failed"
            elif phases and all(record["status"] == "completed" for record in phases):
                status = "applied"
            elif any(record["status"] == "running" for record in phases):
                status = "running"
            else:
                status = "planned"
        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.run_id,
            "deployment_id": self.deployment_id,
            "status": status,
            "updated_at": utc_now(),
            "phases": phases,
        }

    def save(self, status: str | None = None) -> Path:
        payload = self.snapshot(status)
        self._state_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return self._state_path

    def finish(self, status: str) -> dict:
        self.save(status)
        self.event("deployment.completed", status=status)
        return self.snapshot(status)

    # ------------------------------------------------------------------ 读取
    @property
    def state_path(self) -> Path:
        return self._state_path

    @property
    def events_path(self) -> Path:
        return self._events_path

    def read_events(self) -> list[dict]:
        if not self._events_path.exists():
            return []
        return [
            json.loads(line)
            for line in self._events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def _seconds_between(start: str, end: str) -> float:
    fmt = "%Y-%m-%dT%H:%M:%S"
    a = datetime.strptime(start[:19], fmt)
    b = datetime.strptime(end[:19], fmt)
    return round(max((b - a).total_seconds(), 0.0), 2)
