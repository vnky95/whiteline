# Contributing

Issues and focused pull requests are welcome. Include your OS, Python version,
llama.cpp build, model architecture and reproduction steps when reporting bugs.
Remove private paths and prompts from logs before sharing.

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

Unit tests use small generated GGUF headers and mocks. Live smoke tests require
local model files and llama.cpp. See the README for opt-in commands.

Keep runtime dependencies minimal. Add tests for changed behavior, especially
profile invalidation, worker cleanup and streaming. Never commit model weights,
local profiles or credentials. For performance changes, report the hardware,
llama.cpp build, prompts, repetitions and end-to-end latency.

## Release checklist

1. Update the version in `src/whiteline/__init__.py` and `CHANGELOG.md`.
2. Run the unit tests and applicable live smoke tests.
3. Run `python -m build` and `python -m twine check dist/*`.
4. Verify CI on Windows, Linux and macOS.
5. Review the distributions and create a release tag and notes when ready.

Publishing to a package index or GitHub requires maintainer authorization.

## PyPI publishing

Configure a PyPI Trusted Publisher for GitHub owner `vnky95`,
repository `whiteline`, workflow `publish.yml` and environment `pypi`.
For a new project, use the pending publisher form in PyPI account settings.
The Publish to PyPI workflow publishes on a new GitHub release, or can be
dispatched manually with an existing version tag.
