# Repo Template

Sets up a repo to the ninerealmlabs standard: git hooks with their tool configurations, a default-ignore `.gitignore`, and GitHub setup (a Renovate config and CI workflows).
A script applies the matching GitHub rulesets and repo settings.

Hooks are declared in a `.pre-commit-config.yaml`, which is read by both [prek](https://github.com/j178/prek) (the default runner) and [pre-commit](https://pre-commit.com/) itself.

[copier](https://copier.readthedocs.io/) renders these files from your answers to a survey.

## Quick Start

### Prerequisites

We will use [uv](https://docs.astral.sh/uv/) to install and run tools in isolated environments.

If your repo already uses `prettier`, the template keeps it as the web formatter, and its hook expects to find the tool available in your path.
You may need to install it.

### Install `copier` and a hook runner

```sh
# install copier and its dependencies
uv tool install copier --with copier-templates-extensions --with jinja2-time
# we want to manage git hooks, so ensure a runner is available
uv tool install prek
# ...or, if you prefer pre-commit
# uv tool install pre-commit
```

`prek` is a drop-in reimplementation of `pre-commit` in Rust: it reads the same `.pre-commit-config.yaml` and supports the same `run` / `install` commands, but is considerably faster and manages its own tool environments.
Substitute `pre-commit` for `prek` in the commands below if that is the runner you use.

### Generate your custom configuration with `copier` [docs](https://copier.readthedocs.io/en/stable/generating/)

1. Run `copier` in your local repo

   ```sh
   copier copy --trust "gh:ninerealmlabs/repo-template" "$(git rev-parse --show-toplevel)"
   ```

2. Answer the questionnaire

   `Copier` will render your configuration based on your selection.
   Then it will commit these new changes automatically (but it will not push the commit).
   This allows you to have a clean git status before running `prek run --all-files` to ensure your repo is in compliance with your new configuration.

3. Run `prek run --all-files` and fix any errors that the checks have found

4. Run `prek install` so the checks run on every commit

5. Commit

### Detection

Where the template can work out what your repo already uses, it does, rather than making you say so:

| Value             | Detected from                                                                                                  | Fallback |
| ----------------- | -------------------------------------------------------------------------------------------------------------- | -------- |
| hook runner       | installed git hook shims, a `prek.toml`, how CI pipelines invoke the runner, or which runner is on your `PATH` | `prek`   |
| `web_format_tool` | an existing `.pre-commit-config.yaml`, biome or prettier config files, or `package.json` dependencies          | `biome`  |

The hook runner is **not** a survey question.
Both runners read the same `.pre-commit-config.yaml`, so the detected value only decides which one the generated comments and post-copy instructions point at.
It is deliberately not recorded in `.copier-answers.yaml`, so it is recomputed on every run and follows your repo if you switch runners.

`web_format_tool` is not a survey question either.
New projects get Biome; Prettier is kept only for a repo that already uses it.
Like the hook runner, it is not recorded in `.copier-answers.yaml` and is recomputed on every run.
To move a Prettier project to Biome, run `copier update --trust --data web_format_tool=biome` once; after that, detection finds the Biome hook.

## Features

(opinionated) configuration of formatting and linting tools, including:

- [prek](https://github.com/j178/prek) - A fast Rust reimplementation of pre-commit, and the default hook runner
- [pre-commit](https://pre-commit.com/) - The original git hook framework, selectable as an alternative
- [EditorConfig](https://editorconfig.org/) - Maintains consistent coding styles across various editors and IDEs
- [Biome](https://biomejs.dev/) - A fast formatter and linter for JS, TS, JSON, CSS, and HTML; the default web formatter.
  It also formats YAML whenever `yaml` is enabled, alongside yamllint for linting
- [check-jsonschema](https://github.com/python-jsonschema/check-jsonschema) - Validates GitHub Actions workflows and composite actions against the SchemaStore schemas
- [hadolint](https://github.com/hadolint/hadolint) - A smarter Dockerfile linter that ensures best practice Docker images
- [mdformat](https://github.com/hukkin/mdformat) - A markdown formatter
- [Prettier](https://github.com/prettier/prettier) - Opinionated code formatter (JS, TS, JSON, CSS, HTML, Markdown, YAML), kept as the web formatter for repos that already use it
- [ruff](https://github.com/astral-sh/ruff) - An extremely fast Python linter and code formatter; also formats python code blocks inside markdown when both `python` and `markdown` are enabled
- [rumdl](https://github.com/rvben/rumdl-pre-commit?tab=readme-ov-file) - A markdown linter and formatter
- [shellcheck](https://github.com/koalaman/shellcheck) - A static analysis tool for shell scripts (sh, bash)
- [typos](https://github.com/crate-ci/typos) - A source code spell checker
- [yamllint](https://github.com/adrienverge/yamllint) - A linter for YAML files
- [zizmor](https://github.com/zizmorcore/zizmor) - Audits the security posture of GitHub Actions workflows; `check-jsonschema` validates their shape, not their safety

### Default-ignore `.gitignore`

The template writes a `.gitignore` that ignores everything (`*`) and re-includes only the files the template renders and common project directories (`.github/`, `docs/`, `scripts/`, `src/`, `tests/`).
A new file an agent or tool drops into the repo stays out of git until you list it.
The cost is that every new top-level file or directory needs its own line, or `git add` skips it:

```gitignore
!/charts/
!/charts/**
```

Copier writes the file only when the project has none, so an existing `.gitignore` is never replaced, and your additions survive `copier update`.

### GitHub repo setup

With `github` on (the default), the template writes `.github/renovate.json5`, which extends this repo's shared Renovate preset:

```json5
extends: ["github>ninerealmlabs/repo-template//.github/renovate/default.json5"]
```

Renovate reads the preset from this repo's default branch on every run, so a change to the preset reaches every project that extends it without a `copier update`.
Copier writes the file only when it is absent, so a project's own Renovate settings are kept.
Renovate reads `.github/renovate.json5` before `.renovaterc*`, so a project with a `.renovaterc*` file should move its settings into `.github/renovate.json5` and delete the old file.
A project with `renovate.json` or `renovate.json5` at the root keeps using that file, and the rendered one is unused.

The preset turns on auto-merge for these updates, once their release is old enough and the PR's required checks pass:

- patch releases of the pre-commit hooks the template installs
- minor, patch, and digest updates of GitHub Actions
- digest updates of `ghcr.io/ahgraber/**` and `ghcr.io/ninerealmlabs/**` container images

To review every Renovate PR by hand in one project instead, add this rule to its `.github/renovate.json5`.
A project's own rules apply after the preset's, so this rule wins:

```json5
packageRules: [{ matchPackageNames: ["*"], automerge: false }],
```

With auto-merge off, `renovate-approve.yaml` never runs, because it starts only when Renovate turns on auto-merge for a PR.

`github` also writes these workflows to `.github/workflows/`.
Copier updates them like any other rendered file, and every action in them is pinned to a commit SHA.

| Workflow                | What it does                                                                                     | Status check |
| ----------------------- | ------------------------------------------------------------------------------------------------ | ------------ |
| `renovate.yaml`         | Runs Renovate every 6 hours as your own GitHub App                                               | —            |
| `prek.yaml`             | Runs the hooks on the files a PR or a push to `main` changed                                     | `prek`       |
| `pr-title.yaml`         | Fails a PR whose title is not a Conventional Commit; written only with `conventional_commits` on | `pr-title`   |
| `renovate-approve.yaml` | Approves a Renovate PR once Renovate turns on auto-merge, in organization repos only             | —            |

`renovate.yaml` needs the GitHub App that runs Renovate installed on the repo, its client ID in the variable `BOT_APP_CLIENT_ID`, and its private key in the secret `BOT_APP_PRIVATE_KEY`.
Until both are set, every run fails with the error "Renovate app not set up", which names what to set.
`pr-title.yaml` exists because a squash merge uses the PR title as the commit subject, and the `commit-msg` hook never sees that title.
`renovate-approve.yaml` lets Renovate auto-merge where a ruleset requires one approval.
It needs the organization setting "Allow GitHub Actions to create and approve pull requests", and it skips personal repos.
It also needs the variable `BOT_APP_SLUG`, set to the slug of the GitHub App that runs Renovate.
The slug is the app's name as it appears in the app's URL, `https://github.com/apps/<slug>`, and in the author of its PRs, `<slug>[bot]`; it is not the app ID or the client ID.
For example, an app whose PRs show the author `my-renovate-bot[bot]` has the slug `my-renovate-bot`.
Set it as an organization variable to cover every repo, or as a repo variable on each repo if you are not an organization admin.
Personal repos do not need it.
It approves only when that app opened the PR and that app caused the event (pushed the commit or turned on auto-merge), so a commit a collaborator pushes to a Renovate branch is never approved.
Without the variable it approves nothing, and Renovate PRs wait for a human approval.
A repo that already has a workflow with one of these names gets a conflict on `copier update`; keep one version.

### GitHub rulesets and repo settings

Copier writes files only, so GitHub settings come from a separate script, `scripts/github_settings.py`.
It applies one policy to every active repo of a GitHub user or organization: not archived, not a fork, and, for a user account, public.

| Setting                 | User account                                                            | Organization                                                                |
| ----------------------- | ----------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| Default branch          | PR, signed commits, no force-push/deletion                              | Same                                                                        |
| Approvals               | None                                                                    | One, and resolved conversations; a push after approval removes the approval |
| Admin bypass            | Always, including a direct push                                         | Only by merging a PR                                                        |
| Merge method            | Squash only                                                             | Same                                                                        |
| Tags                    | Only an admin or the bot app                                            | Same                                                                        |
| Actions may approve PRs | No                                                                      | Yes (`renovate-approve.yaml` needs it)                                      |
| Required status checks  | `prek` and `pr-title`, when their workflow exists on the default branch | Same                                                                        |

The script also sets the `GITHUB_TOKEN` default to read-only, turns on auto-merge and branch deletion after merge, and turns on Dependabot alerts.
Public repos also get secret scanning, push protection, and private vulnerability reporting.
Rerunning it updates its two rulesets (`standard: default branch` and `standard: tags`) in place and keeps any status check already required.
It reports other rulesets and classic branch protection but does not change them.

It needs `gh` logged in as an admin of the repos.
Organization settings also need the `admin:org` scope (`gh auth refresh -h github.com -s admin:org`).
Without `--apply`, it only reads and prints what it would change:

```sh
# Preview, then apply, for one repo
scripts/github_settings.py ninerealmlabs --repo my-repo --bot-app my-bot-app
scripts/github_settings.py ninerealmlabs --repo my-repo --bot-app my-bot-app --apply
```

`--bot-app` names the GitHub App slug that may create tags.
Without it, only admins can create tags, and a release workflow that tags as the app fails.
One setting stays manual: Settings > General > Pull Requests > "Collaborators only".

#### Common problems after running the script

These follow from the standard, so fix the repo rather than loosening the setting.

- **A workflow fails with "Resource not accessible by integration".**
  The script makes `GITHUB_TOKEN` read-only by default, and the workflow writes with it (pushes, tags, creates a release, comments on a PR) without a `permissions:` block.
  Add a `permissions:` block to that workflow or job that grants only what it writes, for example `contents: write` to push or release, `pull-requests: write` to comment.
- **A PR waits forever on `prek` or `pr-title` ("Expected — Waiting for status to be reported").**
  The ruleset requires the check, and no workflow on the PR's branch reports it.
  If the branch predates the workflow, update it from the default branch.
  If the workflow was deleted, restore it with `copier update --trust`; the script keeps a required check once it has added it.
- **Renovate PRs in an organization repo wait for approval.**
  Set the variable `BOT_APP_SLUG` (organization or repo) to the Renovate app's slug, the name in its PRs' author `<slug>[bot]`, and turn on "Allow GitHub Actions to create and approve pull requests".

### Markdown render check (optional)

Answer `markdown_render_check` yes and the template also writes `check_markdown_render.py` into the directory you choose (`scripts` by default).
Formatters rewrap prose and normalize markers, and those edits are supposed to be invisible to a reader — but a reflow can split a link across lines and stop it being a link.
The script renders every markdown file through pandoc before and after a formatting pass and reports only what a reader would see differently, so rewrapping and marker churn stay out of the way.

```bash
# Compare the working tree against HEAD, after running your formatters
./scripts/check_markdown_render.py

# Check what your hooks *would* do, on a throwaway copy of the tree
./scripts/check_markdown_render.py --run-hooks

# Report which dependencies are missing
./scripts/check_markdown_render.py --doctor
```

It is deliberately not wired to a hook: it is a check you run when changing formatter configuration, not on every commit.
It defaults to off because it needs `pandoc`.

### Dependencies and Gotchas

Some hooks rely on tools that must be installed separately (they are not managed by the hook runner):

| Tool                             | Required when                 | Install                                       |
| -------------------------------- | ----------------------------- | --------------------------------------------- |
| [prettier](https://prettier.io/) | `web_format_tool: prettier`   | `npm install -g prettier`                     |
| [pandoc](https://pandoc.org/)    | `markdown_render_check: true` | `brew install pandoc` or `apt install pandoc` |

If these tools are not available in your `$PATH`, the corresponding hooks will fail.

### Other (unrelated) project setup tools

- [gitignore.io - Create Useful .gitignore Files For Your Project](https://www.toptal.com/developers/gitignore)

## Update your custom configuration with `copier` [docs](https://copier.readthedocs.io/en/stable/updating/)

> **!! DO NOT MANUALLY UPDATE `copier-answers` file!!**

1. Navigate to project directory: `cd <git project dir>`

2. Ensure a `feature` branch is checked out.

3. Commit (or stash) current work.
   Copier will not work with "unclean" file statuses.

4. Run `copier update`.
   This will try to render files based on the _latest_ release of `common`:

   ```sh
   copier update --trust . --answers-file .copier-answers.yaml
   ```

> If `copier` is unable to resolve the diff between current and latest revisions, it will create `*.rej` files that
> contain the unresolved differences. These must be reviewed (and resolved/implemented) prior to commit (this is
> enforced by a hook)

### What does `copier update` do?

`copier` documentation provides a [good overview of how the update process works](https://copier.readthedocs.io/en/latest/updating/#how-the-update-works) -- but TLDR:

- It renders a fresh project from the _latest_ template version
- Then it compares current vs new to get the diffs
- Next it updates the current project with the latest template changes (asking confirmation)
- Finally, it re-applies the previously obtained diff, and then run the post-migrations

## For AI coding agents

The documentation site publishes machine-readable context so an agent can apply and maintain this template without being walked through it:

| Artifact                                                                     | Contents                                                  |
| ---------------------------------------------------------------------------- | --------------------------------------------------------- |
| [Agent skill](https://ninerealmlabs.github.io/repo-template/skills.html)     | Workflows, gotchas, and references for using the template |
| [llms.txt](https://ninerealmlabs.github.io/repo-template/llms.txt)           | Indexed overview: commands, questions, detection behavior |
| [llms-full.txt](https://ninerealmlabs.github.io/repo-template/llms-full.txt) | Full context in one file, including troubleshooting       |

Install the skill into an agent with:

```sh
great-docs skill install https://ninerealmlabs.github.io/repo-template/
```

## Local development

1. Install development dependencies

   ```sh
   uv sync
   ```

2. Build the documentation site

   The site is generated by [Great Docs](https://posit-dev.github.io/great-docs/), which renders through [Quarto](https://quarto.org/).
   Both come from `uv sync`, so no separate Quarto install is needed — the `quarto-cli` package brings the pandoc build Quarto expects, which a system Quarto does not always match.

   ```sh
   uv run great-docs build     # output in great-docs/_site/
   uv run great-docs preview   # local server on port 3000
   ```

   `great-docs/` is regenerated on every build and is gitignored; edit the sources instead.
   The homepage comes from this `README.md`, the license page from `LICENSE`, and the changelog from published GitHub Releases.
   `llms.txt` and `llms-full.txt` are hand-written under `site_root/`, which Great Docs copies to the root of the built site.

3. Test updates

   You can run `repo-template` to update itself using:

   ```sh
   # use current branch's committed files ("HEAD") to run repo-template on itself
   copier recopy --trust --vcs-ref "HEAD" /path/to/repo-template  --answers-file .copier-answers.yaml
   ```

   `--trust` is required: `copier.yaml` loads `extensions/detect.py`, which inspects the target repo to detect the `hook_runner` and `web_format_tool` values.

4. Test the GitHub settings script

   The tests use a fake `gh` and never call GitHub.

   ```sh
   uv run --no-project --with pytest pytest tests/test_github_settings.py
   # or run the file itself; it installs pytest from its inline metadata
   tests/test_github_settings.py
   ```
