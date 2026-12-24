"""Per-execution controls for checking optimized paths against full evaluation."""
from contextvars import ContextVar

# The validation benchmark sets this in a fresh process with disk reuse off.
# Other requests (including concurrent authoring) retain their own mode.
exhaustive = ContextVar("exhaustive", default=False)
