"""Runtime graph compatibility facade.

The compiler is owned by ``algorithm_runtime_engine`` so algorithm validation
and the business runtime cannot drift. Existing Runtime API imports remain
stable for callers and tests.
"""

from algorithm_runtime_engine import RuntimeGraphCompiler, evaluate_condition

__all__ = ["RuntimeGraphCompiler", "evaluate_condition"]
