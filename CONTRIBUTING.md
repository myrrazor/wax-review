# Contributing

## Development setup

Use Python 3.10 or newer. The broker and offline verifier use `cryptography` for Ed25519. The installed agent hooks still use only the standard library. From the repository root, install the development checkout in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e .
python3 -m wax_review init
python3 -m wax_review serve
```

`init` prints an administrator key. Store it privately. `serve` listens on `127.0.0.1:3000` by default. The README walks through a first local approval.

## Tests

From the repository root:

```sh
PYTHONPATH=. python3 -m unittest discover -v -s tests
```

## Checks before a pull request

Run the hand-run CI script:

```sh
./scripts/ci.sh
examples/demo_lma5403.sh
```

`scripts/ci.sh` byte-compiles the package and the tests, runs the full unittest suite with warnings shown, and checks that `SECURITY.md` exists. It exits non-zero if any step fails. This repository does not include a GitHub Actions workflow, so run the script locally before opening a pull request.

## Pull requests

Open a small, focused pull request and leave unrelated changes out of it. Do not commit secrets, access keys, webhook URLs, request contents, or personal data.

Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).
