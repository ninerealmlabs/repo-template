# repo-template tasks. Run `just` (or `just --list`) to see the recipes by group.
# Every recipe runs from the repository root.

# List the available recipes.
default:
    @just --list

# --- github ------------------------------------------------------------------

# For example: `just github-settings ninerealmlabs --repo my-repo --bot-app my-bot-app`
[doc("Preview the standard GitHub settings for OWNER's repos; add `--apply` to apply them.")]
[group('github')]
[positional-arguments]
github-settings owner *args:
    scripts/github_settings.py "$@"

# --- docs --------------------------------------------------------------------

# Build the documentation site into great-docs/_site/.
[group('docs')]
docs-build:
    uv run great-docs build

# Serve the documentation site locally on port 3000.
[group('docs')]
docs-preview:
    uv run great-docs preview

# --- check -------------------------------------------------------------------

# Run the tests for scripts/. They use a fake `gh` and never call GitHub.
[group('check')]
[positional-arguments]
test *args:
    tests/test_github_settings.py "$@"

# Run every hook over the whole tree.
[group('check')]
check-hooks:
    prek run --all-files
