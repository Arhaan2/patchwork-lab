# Patchwork Lab

## Standalone development

For an independent clone, follow the [installation and verification instructions](README.md#run-an-episode). The verified configuration is CPython 3.12.15 on macOS arm64. Keep runtime requirements and development tools in `pyproject.toml`, and reproduce the development environment with `uv.lock`.

Preserve the generator version and the identity of recorded episodes. Changes to generation or grading should include checks for deterministic replay, shared policy boundaries and the held-out fixtures. Report measured outcomes with the seed window, split, platform, interpreter and action budget. The reference policy measures scripted solvability. Claims about learning require an actual training and evaluation run.

Use the bundled synthetic fixtures, corpus and CPU implementation for verification. Keep credentials, editor settings, private environments, caches, model weights and generated training outputs outside version control.

## Shared RL workspace

When this project sits directly inside the RL learning workspace, read the [shared workspace instructions](../AGENTS.md) and the parent's `pyproject.toml` and `uv.lock`. From the project directory use the parent launcher and interpreter:

```sh
../bin/rl python -m patchwork_lab demo --seed 17
../bin/rl test
../bin/rl run ruff check .
../bin/rl run ruff format --check .
```

The launcher selects the parent `.venv` and preserves the calling directory. Keep routine local package changes in the shared environment using the parent's dependency workflow. Validate publication from a separate clean copy with only this project's declared dependencies.
