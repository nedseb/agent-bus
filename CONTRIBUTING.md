# Contributing

## Workflow

1. **Open an issue** (or pick one) and describe the problem. Every change starts there, even a small
   one.
2. **Create a branch** from `main`, named `<type>/<kebab-case>`, for example `fix/wake-retry-delay`.
3. **Open a pull request** whose description closes the issue (`Closes #12`).
4. The CI must be green. Pull requests are **squash-merged**: the title becomes the commit message.

Nobody pushes directly to `main`.

## Setup

You need Linux, Python 3.11 or later, Node.js 24.10 or later (commit checks only), `make` and
`shellcheck`.

```bash
make setup    # tools in .venv and node_modules, plus the git hooks
make ci       # lint, types, shell scripts, workflows and tests: same checks as the CI
make format   # fix formatting
```

If you use agent-bus while working on it, develop in a **separate clone or worktree**. The installed
commands are symlinks, so editing the installed clone changes your running agents.

The tests use temporary directories and fake agent commands. They do not touch your configuration and
do not call any model.

## Code

- The runtime uses the Python standard library only. Development tools go in `requirements-dev.txt`.
- A fix comes with a test that fails without it.
- Hooks must stay fast and must never block or crash an agent.
- Keep project-specific rules out of the code: that is what `wake_rules` is for.

## Commits

Commit messages and pull request titles follow
[Conventional Commits](https://www.conventionalcommits.org/), in English:

```text
fix(wake): retry after a connection error
```

Types: `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `style`, `ci`, `build`, `chore`, `revert`.

Husky checks the branch name and runs `make lint` before each commit, then commitlint checks the
message. The CI repeats these checks.

## Releases

Releases are automatic. After each merge into `main`, once the CI passes, semantic-release reads the
new commits:

| Commit | Release |
| --- | --- |
| `fix`, `perf` | Patch |
| `feat` | Minor |
| `!` or a `BREAKING CHANGE:` footer | Major |
| Other types | None |

It creates the `vX.Y.Z` tag and the GitHub release with its notes. Nothing is committed back to `main`,
so there is no version number to edit: the code reads it from the tag.
