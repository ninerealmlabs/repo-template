# Contributing to repo-template

This file is for people who change the template itself.
To apply the template to a repo, see the [documentation site](https://ninerealmlabs.github.io/repo-template/).

`AGENTS.md` holds the rules for template changes: Jinja patterns, which docs to keep in sync, and what to check before a commit.
Read it before your first change.

## Set up

You need [uv](https://docs.astral.sh/uv/), [prek](https://github.com/j178/prek), and [just](https://just.systems/).

```sh
uv sync        # installs Great Docs and Quarto for the docs site
prek install   # runs the hooks on every commit
just           # lists the recipes
```

## Recipes

| Recipe                              | What it does                                                                  |
| ----------------------------------- | ----------------------------------------------------------------------------- |
| `just check-hooks`                  | Runs every hook over the whole tree                                           |
| `just test`                         | Runs the tests for `scripts/`; they use a fake `gh` and never call GitHub     |
| `just docs-build`                   | Builds the site into `great-docs/_site/`                                      |
| `just docs-preview`                 | Serves the site on port 3000                                                  |
| `just github-settings OWNER [ARGS]` | Previews the GitHub settings for `OWNER`'s repos; add `--apply` to apply them |

## The docs site

[Great Docs](https://posit-dev.github.io/great-docs/) builds the site and renders it through [Quarto](https://quarto.org/).
Both come from `uv sync`.

- The homepage is `README.md`, and the license page is `LICENSE`.
- The guide pages are in `user_guide/`; `great-docs.yml` sets their sidebar order.
- The changelog comes from published GitHub Releases.
- `site_root/llms.txt` and `site_root/llms-full.txt` are written by hand, and copied to the root of the site.
- `great-docs/` is rebuilt on every build and ignored by git; edit the sources instead.

Links in `README.md` use full site URLs, because the site does not publish the repo's other files.

## Try a change on this repo

This repo uses its own template.
To see what a template change renders, commit it, then render the template from `HEAD` onto this repo:

```sh
copier recopy --trust --vcs-ref HEAD --answers-file .copier-answers.yaml .
```

Review the result with `git diff`.
Keep what belongs to the change, and restore what this repo does differently from the template with `git restore -p`.
For example, this repo keeps its own `AGENTS.md` and extra hooks for the workflows under `template/`.

## Releases

Copier renders the latest release, not `main`, so a merged change reaches users only when a release includes it.
`.github/workflows/release.yaml` creates a release on the first day of each month.
To release sooner, run the "Release" workflow by hand from the Actions tab.

Versions are `YYYY.M.P`: the year, the month, and a patch number that starts at 0 each month.
The workflow chooses the next number from the latest GitHub Release, so every tag needs a published Release.

Each published release rebuilds and publishes the docs site.
The site does not change between releases, so it always describes what Copier renders.
