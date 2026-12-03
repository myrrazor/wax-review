# Contributing

## Development setup

Use Python 3.10 or newer. The broker, hooks, and tests use the Python standard library only. Run commands from the repository root so Python can import this checkout:

```sh
python3 -m reviewrelay init
python3 -m reviewrelay serve
```

`init` prints an administrator key. Store it privately. `serve` listens on `127.0.0.1:3000` by default. The README walks through a first local approval.

To install the `reviewrelay` console script into an environment, run `python3 -m pip install -e .` from the repository root.

## Tests

From the repository root:

```sh
PYTHONPATH=. python3 -m unittest discover -v -s tests
```

## Checks before a pull request

Run the hand-run CI script:

```sh
./scripts/ci.sh
```

`scripts/ci.sh` byte-compiles the package and the tests, runs the full unittest suite with warnings shown, and checks that `SECURITY.md` exists. It exits non-zero if any step fails. This repository does not include a GitHub Actions workflow, so run the script locally before opening a pull request.

## Pull requests

Open a small, focused pull request and leave unrelated changes out of it. Do not commit secrets, access keys, webhook URLs, request contents, or personal data.

Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).
