"""
小墨 · 任务调度引擎
Orchestrates all modules — scheduling, execution, monitoring, recovery.
"""

import time
import json
import threading
from datetime import datetime, timedelta
from typing import Callable, Optional
from enum import Enum
from dataclasses import dataclass, field

from loguru import logger

from .config import cfg
from .database import db, Account, ContentTask, ScheduleRule


class TaskPriority(Enum):
    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


@dataclass
class Task:
    """A unit of work in the automation pipeline."""
    id: str
    name: str
    module: str          # content_factory, interaction, health, risk
    action: str          # generate_note, like, check_health, detect_risk
    params: dict = field(default_factory=dict)
    priority: TaskPriority = TaskPriority.NORMAL
    account_id: Optional[int] = None
    platform: str = "xiaohongshu"
    scheduled_at: Optional[datetime] = None
    retry_count: int = 0
    max_retries: int = 3
    callback: Optional[Callable] = None

    def __post_init__(self):
        if not self.id:
            self.id = f"{self.module}_{self.action}_{int(time.time()*1000)}"


class TaskResult:
    def __init__(self, success: bool, data: Optional[dict] = None, error: Optional[str] = None):
        self.success = success
        self.data = data or {}
        self.error = error
        self.executed_at = datetime.utcnow()


class ModuleRegistry:
    """Registry for all operational modules — allows engine to discover and invoke them."""

    def __init__(self):
        self._modules: dict[str, dict[str, Callable]] = {}  # module -> {action -> handler}

    def register(self, module_name: str, handler: object):
        """Register a module class. It should have methods matching action names."""
        self._modules[module_name] = handler
        logger.info(f"📦 Module registered: {module_name} ({type(handler).__name__})")

    def get_handler(self, module: str) -> Optional[object]:
        return self._modules.get(module)

    def list_modules(self) -> list[str]:
        return list(self._modules.keys())


class TaskEngine:
    """
    小墨 · 任务引擎
    Core orchestrator — receives tasks, dispatches to modules, monitors execution.
    """

    def __init__(self, worker_count: int = 3):
        self.registry = ModuleRegistry()
        self._workers = worker_count
        self._task_queue: list[Task] = []
        self._running = False
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._results: dict[str, TaskResult] = {}

    def start(self):
        """Start the task engine workers."""
        if self._running:
            logger.warning("Engine already running")
            return

        self._running = True
        for i in range(self._workers):
            t = threading.Thread(target=self._worker_loop, name=f"worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        logger.info(f"🚀 Task engine started with {self._workers} workers")

    def stop(self):
        """Gracefully shut down the engine."""
        self._running = False
        for t in self._threads:
            t.join(timeout=5)
        logger.info("🛑 Task engine stopped")

    def submit(self, task: Task) -> str:
        """Submit a task to the queue. Returns task ID."""
        with self._lock:
            self._task_queue.append(task)
            # Sort by priority (higher first), then by schedule time
            self._task_queue.sort(
                key=lambda t: (t.priority.value, t.scheduled_at or datetime.min),
                reverse=True,
            )
        logger.debug(f"📥 Task queued: {task.name} [{task.id}]")
        return task.id

    def get_result(self, task_id: str) -> Optional[TaskResult]:
        return self._results.get(task_id)

    def _worker_loop(self):
        """Worker thread: pull tasks and execute."""
        while self._running:
            task = None
            with self._lock:
                if self._task_queue:
                    task = self._task_queue.pop(0)

            if task is None:
                time.sleep(0.5)
                continue

            # Check if task is scheduled for the future
            if task.scheduled_at and task.scheduled_at > datetime.utcnow():
                with self._lock:
                    self._task_queue.append(task)
                time.sleep(10)  # Recheck later
                continue

            self._execute_task(task)

    def _execute_task(self, task: Task):
        """Route task to the appropriate module handler."""
        logger.info(f"⚡ Executing task: {task.name} [{task.id}]")

        handler = self.registry.get_handler(task.module)
        if handler is None:
            result = TaskResult(False, error=f"Module '{task.module}' not registered")
            self._results[task.id] = result
            return

        # Try to find action method on handler
        action_method = getattr(handler, task.action, None)
        if action_method is None:
            result = TaskResult(False, error=f"Action '{task.action}' not found on module '{task.module}'")
            self._results[task.id] = result
            return

        try:
            output = action_method(**task.params)
            result = TaskResult(True, data=output if isinstance(output, dict) else {"result": output})
        except Exception as e:
            logger.error(f"❌ Task {task.id} failed: {e}")
            if task.retry_count < task.max_retries:
                task.retry_count += 1
                task.priority = TaskPriority(task.priority.value + 1)  # bump priority
                logger.info(f"🔄 Retrying task {task.id} ({task.retry_count}/{task.max_retries})")
                with self._lock:
                    self._task_queue.insert(0, task)
                result = TaskResult(False, error=str(e))
            else:
                result = TaskResult(False, error=f"Max retries exceeded: {e}")

        self._results[task.id] = result

        if task.callback:
            try:
                task.callback(result)
            except Exception as e:
                logger.error(f"Callback failed for task {task.id}: {e}")

    @property
    def queue_size(self) -> int:
        with self._lock:
            return len(self._task_queue)

    @property
    def stats(self) -> dict:
        success = sum(1 for r in self._results.values() if r.success)
        failed = sum(1 for r in self._results.values() if not r.success)
        return {
            "total_tasks": len(self._results),
            "success": success,
            "failed": failed,
            "queue_size": self.queue_size,
            "workers": self._workers,
            "running": self._running,
        }


# Global engine instance
engine = TaskEngine()
