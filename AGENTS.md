# AGENTS.md

Guidance for AI coding agents working in this repository. Setup and commands: [DEVELOPMENT.md](DEVELOPMENT.md).

- **Nothing imports otel-contract.** Manifests are read as plain YAML so the tool installs alone and runs in
  repos that are not Python.
- **Selector-level parsing only.** The checks read names and labels out of PromQL, LogQL and TraceQL; they are not
  query-language implementations.
- **No pylint suppressions**, above all not `duplicate-code`. Judge pylint by its exit code, not its score.
- 100% line and branch coverage is the gate.
