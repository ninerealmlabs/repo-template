# Repo Template

Repo Template configures your repo to use a standard, good-practice set of checks and safeguards.
Formatters, linters, and a secret scanner run on every commit and every pull request, GitHub refuses a change to `main` that fails them, and Renovate keeps dependencies current.
When the template improves, `copier update` brings the improvement into each repo.

[Copier](https://copier.readthedocs.io/) writes the files: git hooks with their tool settings, a default-ignore `.gitignore`, a [Renovate](https://docs.renovatebot.com/) config, and GitHub workflows that run the checks.
A script then applies the GitHub settings: branch and tag rules, required checks, approvals, and a read-only workflow token.
The files define the checks, and the GitHub settings stop a change that fails them from reaching `main`, so a repo needs both.

Hooks are declared in `.pre-commit-config.yaml`, which both [prek](https://github.com/j178/prek) (the default) and [pre-commit](https://pre-commit.com/) read.

## Quick start

You need git, [uv](https://docs.astral.sh/uv/), [gh](https://cli.github.com/) logged in as an admin of the repo, and a [Renovate app](https://ninerealmlabs.github.io/repo-template/user-guide/github-app.html) installed on the repo with its variables and secret set.
From the root directory of a cloned GitHub repo:

```sh
uv tool install copier --with copier-templates-extensions
uv tool install prek

# 1. Render the template, and answer the questions
copier copy --trust gh:ninerealmlabs/repo-template .

# 2. Run the checks until they pass, install the hooks, commit, and push
prek run --all-files
prek install
git add -A && git commit -m "chore: apply repo-template"
git push

# 3. Make GitHub enforce the checks: preview, then apply
SETTINGS=https://raw.githubusercontent.com/ninerealmlabs/repo-template/<version>/scripts/github_settings.py
uv run "$SETTINGS" OWNER --repo REPO --bot-app SLUG
uv run "$SETTINGS" OWNER --repo REPO --bot-app SLUG --apply
```

In step 3, replace `OWNER` with your account or organization, `REPO` with the repo name, and `SLUG` with the Renovate app's slug.
The address runs the script from release `<version>`.
Push before step 3: the script requires the `prek` and `pr-title` checks only when their workflows are already on `main`.

## Start here

1. [Set up a repo](https://ninerealmlabs.github.io/repo-template/user-guide/set-up-a-repo.html): the same steps, with what to expect after each one.
2. [Protect main with GitHub settings](https://ninerealmlabs.github.io/repo-template/user-guide/protect-main.html): what `scripts/github_settings.py` changes, and what that means for you.
3. If something fails, [troubleshoot](https://ninerealmlabs.github.io/repo-template/user-guide/troubleshoot.html).

## More

- [Update a repo from the template](https://ninerealmlabs.github.io/repo-template/user-guide/update.html)
- [Survey questions](https://ninerealmlabs.github.io/repo-template/user-guide/questions.html): every question, the files and hooks it adds, and what the template detects
- [Renovate and workflows](https://ninerealmlabs.github.io/repo-template/user-guide/renovate-and-workflows.html): the shared Renovate preset, auto-merge, and the four workflows
- [Renovate app](https://ninerealmlabs.github.io/repo-template/user-guide/github-app.html): what the GitHub App that runs Renovate needs
- [Changelog](https://ninerealmlabs.github.io/repo-template/changelog.html)

## For AI coding agents

The documentation site publishes files that an AI coding agent can read to apply and update this template:

| Artifact                                                                     | Contents                                                  |
| ---------------------------------------------------------------------------- | --------------------------------------------------------- |
| [Agent skill](https://ninerealmlabs.github.io/repo-template/skills.html)     | Workflows, gotchas, and references for using the template |
| [llms.txt](https://ninerealmlabs.github.io/repo-template/llms.txt)           | Indexed overview: commands, questions, detection behavior |
| [llms-full.txt](https://ninerealmlabs.github.io/repo-template/llms-full.txt) | Full context in one file, including troubleshooting       |

Install the skill into an agent with:

```sh
great-docs skill install https://ninerealmlabs.github.io/repo-template/
```

## Contributing

To change the template itself, see [CONTRIBUTING.md](https://github.com/ninerealmlabs/repo-template/blob/main/CONTRIBUTING.md).
