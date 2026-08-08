# Python Code Standards

- Prefer explicit named parameters over `**kwargs`; only use `**kwargs` when the function's role is genuinely to forward unknown arguments (e.g. a decorator or adapter), and in that case document every key the function itself consumes
- Never use a mutable object (`list`, `dict`, `set`) as a default argument value; always default to `None` and initialize the object inside the function body
- Do not mutate a caller's input argument unless the function name or its docstring explicitly signals in-place modification; return a new object otherwise
- Raise a specific, descriptive exception to signal failure; do not return `None`, `False`, or `-1` as an error sentinel unless the spec explicitly requires it and the return type annotation reflects it
- Annotate every function signature with type hints; do not accept `Optional[X]` unless `None` carries a distinct semantic meaning — not just because it is a convenient "unset" placeholder