# Contributing

## Workflow

1. **Open an issue** (or pick one) and describe the problem. Every change starts there, even a small
   one.
2. **Create a branch** from `main`, named `<type>/<kebab-case>`, for example `fix/wake-retry-delay`.
3. **Open a pull request** whose description closes the issue (`Closes #12`).
4. The CI must be green. Pull requests are **squash-merged**: the title becomes the commit message.

Nobody pushes directly to `main`.

## Setup

You need Linux, Python 3.11 or later, Node.js 24.10 or later (commit checks and OpenSpec only), `make` and
`shellcheck`.

```bash
make setup    # tools in .venv and node_modules, plus the git hooks
make ci       # lint, types, shell scripts, workflows, specs and tests: same checks as the CI
make format   # fix formatting
```

If you use agent-bus while working on it, develop in a **separate clone or worktree**. The installed
commands are symlinks, so editing the installed clone changes your running agents.

The tests use temporary directories and fake agent commands. They do not touch your configuration and
do not call any model.

## Specifications

A change of behavior is described with [OpenSpec](https://github.com/Fission-AI/OpenSpec) before it is
coded. A bug fix, a refactoring or a documentation change does not need it.

1. **Propose**: ask your agent for `/openspec-propose "<idea>"` (Codex: `$openspec-propose`). It writes
   the proposal, the specifications, the design and the tasks in `openspec/changes/<name>/`.
2. **Review** these files and correct them before any code is written.
3. **Apply**: `/openspec-apply-change` works through the tasks, on the branch of the issue.
4. **Archive**: `/openspec-archive-change`, as the last commit of the pull request. It moves the change
   to `openspec/changes/archive/` and updates `openspec/specs/`, which describe the current behavior.

`openspec/specs/` starts empty: each change adds the behavior it touches. `openspec/config.yaml` holds
the context and rules given to agents.

The CLI is pinned in `package.json`: run it as `npx openspec`. After changing its version, run
`npx openspec update` and commit the skills it rewrites in `.agents/skills/` (`.claude/skills/` links to
them). Do not edit these files by hand.

## Code

- The runtime uses the Python standard library only. Development tools go in `requirements-dev.txt`.
- A fix comes with a test that fails without it.
- Hooks must stay fast and must never block or crash an agent.
- Keep project-specific rules out of the code: that is what `wake_rules` is for.
- Use the words of [GLOSSARY.md](GLOSSARY.md) in the code, the texts and the issues.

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

Two `overrides` in `package.json` keep vulnerable packages out of the development tools:

- `@semantic-release/npm` is replaced by the empty package in `.github/no-npm/`, because nothing is published
  to npm and the real one installs the whole `npm` command.
- `tar` is raised to version 8 for OpenSpec. Remove this override once `npm ls tar` shows version 8 without it.
