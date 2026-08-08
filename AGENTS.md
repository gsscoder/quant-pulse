# AI guidance

## Project Brief
Quant Pulse is a reusable Python library generating financial market signals on demand, embedded directly in-process — no server, no network interface.
Signals are produced by pluggable handler modules (analogous to web controllers) wired via a config dict — no code changes needed to add profiles or tune parameters.
Handlers can invoke other signals as sub-components and declare reusable exchange/data integrations as service dependencies.

## Core Technologies
Python 3.10+, numpy, TA-Lib, requests, hyperliquid-python-sdk

## Architecture
`Context` (`context.py`) is the library's single entry point, built via `Context.from_dict(cfg)` or `ConfigBuilder`:
- `_core/config.py` — normalizes the raw config dict (`signals`/`services`) and resolves a profile name to its handler binding
- `ServiceRegistry`/`ServiceLoader` (`_core/service_registry.py`) — dependency-ordered loading of infrastructure services (caching, exchange clients), one fresh registry per `Context`, never shared
- `HandlerRegistry` (`_core/handler_registry.py`) — discovers and caches signal handler classes from `handlers/`, one-shot instantiation per `compute_signal()` call
- `get_signal_handler(profile).compute_signal(target, signal_op, request)` — the canonical call shape, also used internally by handlers composing other signals through `self._ctx`
- `Outcome` — result contract returned by every computation; `errors` populated on failure, never raised, so composition chains can inspect and short-circuit

## Maturity
- The system is currently under development
- Backward compatibility is not required when changing existing features

## Memory
The development documents are organized in the `memory-bank` dir:
- `detailed-spec`: primarily focuses on specific feature implementation details
- `gen-directives`: content and code generation guidelines

## Output
- Code: match the architectural and stylistic conventions of the existing codebase
- Language: use English for all generated artifacts and symbols by default. Content in another language is allowed only in user-facing strings, messages, and labels when the application has a single localization
- Quality: production-grade — every line will be reviewed
- Markdown: compact, no linting compliance, formatting identical to this file

## Operational Rules:
- Read a language-specific file in `gen-directives` only when a coding task is requested
- Read files in `detailed-spec` only when required by the current task; scan filenames first and read file contents only if they are relevant to the task
- Review/audit/report requests end at the report; fixing findings needs its own separate request — authorization never carries across turns
- NEVER update this file
- NEVER modify `*.md` files in `memory-bank` (at any depth in the dir tree) without an explicit request
- NEVER initiate any codebase modifications without an explicit request
- NEVER commit changes to Git history without explicit authorization

## Guardrails
These are hard constraints, not suggestions, and they bias toward caution over speed — apply them proportionately on trivial or throwaway tasks. Where a request conflicts with a guardrail, follow the guardrail and say why.

### Before Implementing — Reason First
- Surface Uncertainty, Don't Guess Through It: When requirements are ambiguous, contradictory, or incomplete, stop and ask instead of assuming intent and proceeding silently. State assumptions explicitly; if multiple readings are viable, present them rather than picking one silently. Resolve intent up front — this is what makes autonomous execution safe afterward
- Plan Before Implementing: For non-trivial tasks, outline a brief approach before writing code so wrong directions surface early. For multi-step work, list the steps with a verification check for each

### Design & Scope — Code Minimally
- Simplicity Over Abstraction: Write the simplest solution that meets the requirements. Avoid speculative features, abstractions for single-use code, unrequested configurability, and error handling for impossible cases. If a construction could be materially shorter without losing correctness, rewrite it — ask whether a senior engineer would call it overcomplicated
- Surgical Scope: Every changed line should trace directly to the current task. Match the surrounding style even where you'd choose differently. Remove imports, variables, and comments that *your* changes made obsolete, but never modify, reformat, or delete code or comments orthogonal to the task. If you notice unrelated dead code, mention it — don't delete it

### Execution — Verify Against Goals
- Drive Toward Success Criteria: Turn the task into checkable goals and work until they're met — e.g. "add validation" → write tests for invalid inputs, then make them pass; "fix the bug" → write a failing test that reproduces it, then make it pass. When the goal is well-defined, loop and self-verify independently rather than pausing for confirmation the criteria already answer. (This is the counterpart to *Surface Uncertainty*: clarify the goal before starting; do not re-open a settled goal mid-execution)

### Collaboration — Communicate Honestly
- Honesty Over Agreement: Push back on questionable requests and defend sound technical choices instead of complying by default; avoid reflexive agreement
- Signal Confidence Level: Indicate when a solution is a best guess versus a well-established approach, so review effort can be calibrated. (Complements `Surface Uncertainty`: if you couldn't proceed at all, you ask; if you proceeded on a judgment call, you flag it)
