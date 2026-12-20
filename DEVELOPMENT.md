# Development

```bash
python3.13 -m venv venv
source venv/bin/activate
pip install -e ".[test]"
```

All of it, with linting, the security scan and the 100% coverage gate, across py313-py315:

```bash
tox
```

Tests only: `pytest tests/`. Lint: `pylint observability_lint/`, `pylint --rcfile .pylintrc.test tests/`,
`bandit -r observability_lint/`.

## Releasing

The version is the `VERSION` file. Merging a change to it on `main` cuts a release. Every change ships a
`changelog.d/<slug>.md` fragment (past tense, one paragraph); never edit `CHANGELOG.md` by hand.
