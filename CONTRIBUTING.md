# Contributing to django-silky

django-silky is a fork of [django-silk](https://github.com/django-commons/django-silk). By contributing you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

Bugs that also exist upstream are best reported to django-silk as well, so both projects get the fix.

## Setup

```bash
python -m venv .venv
.venv/bin/pip install -e . --group test   # pip 25.1 or later
npm install                                # only for SCSS or front-end work
```

## Running things

```bash
DB_ENGINE=sqlite3 .venv/bin/python -m pytest project/tests/ -q   # tests
.venv/bin/python -m flake8 silk                                  # lint
DB_ENGINE=sqlite3 .venv/bin/python project/manage.py runserver    # demo app at /silk/
npm run build                                                     # compile scss/ to silk/static/silk/css/
```

CI also runs the suite on PostgreSQL and MySQL (`.github/workflows/test.yml`). Tests that truncate tables must use `TransactionTestCase`, since a truncate inside a `TestCase` transaction fails on both.

## Pull requests

- Branch from `master` and open the PR against `master`.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/), for example `fix(sql): mask session keys in stored parameters`.
- Add a test that fails before your change and passes after it.
- Add a line to `CHANGELOG.md` for anything a user would notice.
