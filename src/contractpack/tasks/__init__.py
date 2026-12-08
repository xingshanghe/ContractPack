"""Model task registry (W1: register only, no model calls)."""

from contractpack.tasks.registry import ALLOWED_TASKS, TaskRegistry, get_default_registry

__all__ = ["ALLOWED_TASKS", "TaskRegistry", "get_default_registry"]
