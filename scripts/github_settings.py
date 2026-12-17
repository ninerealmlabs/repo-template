#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Apply the standard rulesets and repository settings to every active repo of a GitHub owner.

The policy depends on whether the owner is a user or an organization:

- Both: the default branch needs a PR, signed commits, and no force-push or deletion. Squash is the
  only merge method. Only collaborators (write access or more, apps included) can open a PR. Tags
  can be created, moved, or deleted only by an admin or the bot app. GitHub Actions may approve
  PRs, which the Renovate approval workflow needs.
- User: an admin can bypass the branch rules at any time, including a direct push. No approvals.
- Organization: an admin can bypass the branch rules only by merging a PR. A PR needs one approval
  and resolved conversations, and a push after approval removes the approval.

GitHub blocks `pull_request_target` in public repos unless an Actions event policy allows it. In a
public repo whose default branch has `renovate-approve.yaml`, an Actions policy lets that one
workflow file run on `pull_request_target`, so the Renovate approval workflow can approve.

Dependabot alerts are on, because Renovate reads them to open vulnerability-fix PRs. Dependabot's own
security-update PRs are off, so the two bots do not open the same fix twice.

A status check is required only when its workflow exists on the default branch (`prek.yaml` gives
`prek`, `pr-title.yaml` gives `pr-title`). Checks already required by this script's ruleset are kept.

The bot app is the one a release workflow uses to create tags. Its numeric App ID comes from
`--bot-app`, else from the Actions variable `BOT_APP_ID` on the repo, else from the organization.
The App ID is the number on the app's settings page, not its client ID: the tag ruleset names a
bypass actor only by App ID, and GitHub hides a private app from a lookup by slug.

Rulesets and the Actions policy are matched by name, so running the script again updates them in
place. Other rulesets and classic branch protection are reported, never changed. Without `--apply`,
the script only reads.

Requires `gh`, authenticated as an admin of the repos. Organization-level settings also need the
`admin:org` scope (`gh auth refresh -h github.com -s admin:org`).

Without OWNER, the script works on the one repo that the current directory's git remote points to.

Usage:
    scripts/github_settings.py [OWNER] [--repo NAME ...] [--bot-app APP_ID] [--apply] [--verbose]
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import json
import re
import subprocess
import sys
from typing import Any

BRANCH_RULESET = "standard: default branch"
TAG_RULESET = "standard: tags"
EVENT_POLICY = "standard: renovate-approve on pull_request_target"
APPROVE_WORKFLOW = "renovate-approve.yaml"
BOT_APP_VARIABLE = "BOT_APP_ID"

# Workflow file on the default branch -> the status check its job reports.
WORKFLOW_CHECKS = {"prek.yaml": "prek", "pr-title.yaml": "pr-title"}
# GitHub Actions' app ID. Pinning a check to it stops another app from posting a passing status
# under the same name.
GITHUB_ACTIONS_APP_ID = 15368
# The built-in "Repository admin" role.
ADMIN_ROLE_ID = 5

# REST API version sent with every request. Its breaking changes against 2022-11-28 touch none of the
# fields this script sends or reads: https://docs.github.com/en/rest/about-the-rest-api/breaking-changes
API_VERSION = "2026-03-10"


# --- Policy (pure) ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Request:
    """One GitHub API call the plan makes."""

    method: str
    path: str
    summary: str
    body: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class RepoFacts:
    """What the plan needs to know about one repo, read from GitHub."""

    owner: str
    name: str
    owner_is_org: bool
    private: bool
    workflows: frozenset[str]
    # Ruleset name -> (id, full ruleset), for every ruleset defined on the repo itself.
    rulesets: Mapping[str, tuple[int, Mapping[str, Any]]]
    classic_protection: bool
    bot_app_id: int | None
    # False when GitHub answers 403: rulesets on private repos need a paid plan.
    rulesets_available: bool = True
    # Where bot_app_id came from: "--bot-app", "repo variable", or "organization variable".
    bot_app_source: str | None = None
    # Actions policy name -> id, for policies defined on the repo itself. Read only when the repo
    # needs the event policy.
    policies: Mapping[str, int] = field(default_factory=dict)


def _admin_bypass(owner_is_org: bool) -> dict[str, Any]:
    return {
        "actor_id": ADMIN_ROLE_ID,
        "actor_type": "RepositoryRole",
        "bypass_mode": "pull_request" if owner_is_org else "always",
    }


def existing_checks(ruleset: Mapping[str, Any] | None) -> list[str]:
    """Return the status check names a ruleset already requires."""
    if not ruleset:
        return []
    return [
        check["context"]
        for rule in ruleset.get("rules", [])
        if rule.get("type") == "required_status_checks"
        for check in rule.get("parameters", {}).get("required_status_checks", [])
    ]


def required_checks(workflows: Iterable[str], current: Iterable[str]) -> list[str]:
    """Return the checks to require: those already required, plus those whose workflow exists."""
    detected = {WORKFLOW_CHECKS[w] for w in workflows if w in WORKFLOW_CHECKS}
    return sorted(detected | set(current))


def branch_ruleset(owner_is_org: bool, checks: Iterable[str]) -> dict[str, Any]:
    """Return the default-branch ruleset."""
    rules: list[dict[str, Any]] = [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        # Blocks merge commits from every path, including a direct push through the bypass.
        {"type": "required_linear_history"},
        {"type": "required_signatures"},
        {
            "type": "pull_request",
            "parameters": {
                "allowed_merge_methods": ["squash"],
                # A push after approval removes the approval, so the approval workflow's approval of a
                # Renovate PR does not carry over to commits a collaborator adds later.
                "dismiss_stale_reviews_on_push": owner_is_org,
                "require_code_owner_review": False,
                "require_last_push_approval": False,
                "required_approving_review_count": 1 if owner_is_org else 0,
                "required_review_thread_resolution": owner_is_org,
            },
        },
    ]
    contexts = list(checks)
    if contexts:
        rules.append(
            {
                "type": "required_status_checks",
                "parameters": {
                    "do_not_enforce_on_create": True,
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [
                        {"context": c, "integration_id": GITHUB_ACTIONS_APP_ID} for c in contexts
                    ],
                },
            }
        )
    return {
        "name": BRANCH_RULESET,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "bypass_actors": [_admin_bypass(owner_is_org)],
        "rules": rules,
    }


def tag_ruleset(bot_app_id: int | None) -> dict[str, Any]:
    """Return the tag ruleset. Tag rules allow only `always` bypass, for users and orgs alike."""
    bypass = [{"actor_id": ADMIN_ROLE_ID, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
    if bot_app_id is not None:
        bypass.append({"actor_id": bot_app_id, "actor_type": "Integration", "bypass_mode": "always"})
    return {
        "name": TAG_RULESET,
        "target": "tag",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
        "bypass_actors": bypass,
        "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
    }


def repo_settings(private: bool) -> dict[str, Any]:
    """Return the repository settings for `PATCH /repos/{owner}/{repo}`."""
    settings: dict[str, Any] = {
        "allow_squash_merge": True,
        "allow_merge_commit": False,
        "allow_rebase_merge": False,
        "squash_merge_commit_title": "PR_TITLE",
        "squash_merge_commit_message": "COMMIT_MESSAGES",
        "allow_auto_merge": True,
        "delete_branch_on_merge": True,
        "allow_update_branch": True,
        # Only people with write access, and apps such as the Renovate app, can open PRs.
        "pull_request_creation_policy": "collaborators_only",
    }
    # Secret scanning is free only on public repos; a private repo needs a paid add-on.
    if not private:
        settings["security_and_analysis"] = {
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"},
        }
    return settings


def needs_event_policy(private: bool, workflows: Iterable[str]) -> bool:
    """Return whether the repo needs the policy that lets the Renovate approval workflow run.

    GitHub blocks `pull_request_target` by default only in public repos.
    """
    return not private and APPROVE_WORKFLOW in workflows


def event_policy() -> dict[str, Any]:
    """Return the Actions policy that allows `pull_request_target` for the approval workflow only.

    The rule lists the events the matched workflow may run on, so the file runs on
    `pull_request_target` and on nothing else.
    """
    return {
        "name": EVENT_POLICY,
        "enforcement": "active",
        "conditions": {"workflow_path": {"include": [f".github/workflows/{APPROVE_WORKFLOW}"], "exclude": []}},
        "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}],
    }


def _upsert(facts: RepoFacts, ruleset: dict[str, Any]) -> Request:
    base = f"/repos/{facts.owner}/{facts.name}/rulesets"
    if ruleset["name"] in facts.rulesets:
        ruleset_id, _ = facts.rulesets[ruleset["name"]]
        return Request("PUT", f"{base}/{ruleset_id}", f"update ruleset '{ruleset['name']}'", ruleset)
    return Request("POST", base, f"create ruleset '{ruleset['name']}'", ruleset)


def plan_repo(facts: RepoFacts) -> list[Request]:
    """Return the API calls that bring one repo to the standard."""
    repo = f"/repos/{facts.owner}/{facts.name}"
    current = facts.rulesets.get(BRANCH_RULESET, (0, None))[1]
    checks = required_checks(facts.workflows, existing_checks(current))
    plan = [
        Request(
            "PATCH",
            repo,
            "squash-only merges, auto-merge, branch cleanup, PRs from collaborators only",
            repo_settings(facts.private),
        ),
        Request(
            "PUT",
            f"{repo}/actions/permissions/workflow",
            "read-only GITHUB_TOKEN, Actions may approve PRs",
            {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": True},
        ),
        # Renovate reads Dependabot alerts to open its own vulnerability-fix PRs, so the alerts stay on
        # and Dependabot's own security-update PRs, which would duplicate Renovate's, are turned off.
        Request("PUT", f"{repo}/vulnerability-alerts", "Dependabot alerts"),
        Request("DELETE", f"{repo}/automated-security-fixes", "no Dependabot security-update PRs"),
    ]
    if not facts.private:
        plan.append(Request("PUT", f"{repo}/private-vulnerability-reporting", "private vulnerability reporting"))
    if needs_event_policy(facts.private, facts.workflows):
        allows = f"{APPROVE_WORKFLOW} may run on pull_request_target"
        if EVENT_POLICY in facts.policies:
            path = f"{repo}/actions/policies/{facts.policies[EVENT_POLICY]}"
            plan.append(Request("PUT", path, f"update policy '{EVENT_POLICY}'; {allows}", event_policy()))
        else:
            summary = f"create policy '{EVENT_POLICY}'; {allows}"
            plan.append(Request("POST", f"{repo}/actions/policies", summary, event_policy()))
    if not facts.rulesets_available:
        return plan
    branch = _upsert(facts, branch_ruleset(facts.owner_is_org, checks))
    plan.append(Request(branch.method, branch.path, f"{branch.summary}; checks: {checks or 'none'}", branch.body))
    tags = _upsert(facts, tag_ruleset(facts.bot_app_id))
    app = f"app {facts.bot_app_id} ({facts.bot_app_source})" if facts.bot_app_id is not None else "no app"
    plan.append(Request(tags.method, tags.path, f"{tags.summary}; tags by admins and {app}", tags.body))
    return plan


def notices(facts: RepoFacts) -> list[str]:
    """Return what the script leaves alone but the owner should look at."""
    if not facts.rulesets_available:
        return ["rulesets skipped: GitHub refused them (HTTP 403); private repos need a paid plan for rulesets"]
    found = [
        f"also has ruleset '{name}' (id {rid}); its rules stack with the standard ones"
        for name, (rid, _) in facts.rulesets.items()
        if name not in {BRANCH_RULESET, TAG_RULESET}
    ]
    if facts.classic_protection:
        found.append("also has classic branch protection on the default branch; its rules stack with the ruleset")
    if facts.bot_app_id is None:
        found.append(
            f"no {BOT_APP_VARIABLE} variable and no --bot-app, so only admins can create tags;"
            " a release workflow that tags as the app fails"
        )
    return found


# --- GitHub access (effects) --------------------------------------------------------------------


class GhError(Exception):
    """A `gh api` call that GitHub answered with an error status."""

    def __init__(self, status: int | None, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}" if status else message)
        self.status = status


@dataclass
class Gh:
    """Thin wrapper over `gh api`. Tests replace it with a fake."""

    calls: list[tuple[str, str]] = field(default_factory=list)

    def api(self, method: str, path: str, body: Mapping[str, Any] | None = None, *, paginate: bool = False) -> Any:
        """Call the API and return the parsed JSON body (None when empty). Raise GhError on failure."""
        self.calls.append((method, path))
        args = ["gh", "api", "--method", method, "-H", f"X-GitHub-Api-Version: {API_VERSION}", path]
        if paginate:
            args += ["--paginate", "--slurp"]
        if body is not None:
            args += ["--input", "-"]
        proc = subprocess.run(  # noqa: S603 -- fixed argv, no shell
            args,
            input=json.dumps(body) if body is not None else None,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            match = re.search(r"HTTP (\d{3})", proc.stderr)
            raise GhError(int(match.group(1)) if match else None, proc.stderr.strip() or proc.stdout.strip())
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        if paginate and isinstance(data, list):  # --slurp wraps each page in an outer list
            return [item for page in data for item in page]
        return data

    def repo_here(self) -> tuple[str, str]:
        """Return (owner, name) of the GitHub repo that the current directory's git remote points to."""
        proc = subprocess.run(
            ["gh", "repo", "view", "--json", "owner,name"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            raise GhError(None, f"no OWNER given, and no GitHub repo found here: {proc.stderr.strip()}")
        data = json.loads(proc.stdout)
        return data["owner"]["login"], data["name"]


def owner_is_org(gh: Gh, owner: str) -> bool:
    """Return whether the owner is an organization rather than a user."""
    return gh.api("GET", f"/users/{owner}")["type"] == "Organization"


def list_repos(gh: Gh, owner: str, is_org: bool) -> list[dict[str, Any]]:
    """Return the owner's active repos: not archived, not forks, and public for a user account.

    Rulesets on a user's private repos need GitHub Pro, so those are out of scope.
    """
    path = f"/orgs/{owner}/repos?type=all&per_page=100" if is_org else f"/users/{owner}/repos?type=owner&per_page=100"
    repos = gh.api("GET", path, paginate=True)
    return [r for r in repos if not r["archived"] and not r["fork"] and (is_org or not r["private"])]


def parse_app_id(value: str, source: str) -> int:
    """Return the App ID in a variable's value. Raise GhError when it is not a number."""
    if not value.strip().isdigit():
        raise GhError(None, f"{BOT_APP_VARIABLE} from {source} is {value!r}, not the app's numeric App ID")
    return int(value)


def bot_app(gh: Gh, base: str, is_org: bool, override: int | None) -> tuple[int | None, str | None]:
    """Return the bot app's ID and where it came from: --bot-app, then the repo variable, then the org's."""
    if override is not None:
        return override, "--bot-app"
    try:
        variable = gh.api("GET", f"{base}/actions/variables/{BOT_APP_VARIABLE}")
        return parse_app_id(variable["value"], "repo variable"), "repo variable"
    except GhError as err:
        if err.status != 404:
            raise
    if is_org:
        # Organization variables visible to this repo; the endpoint returns at most 30 per page.
        shared = gh.api("GET", f"{base}/actions/organization-variables?per_page=30")
        for variable in shared["variables"]:
            if variable["name"] == BOT_APP_VARIABLE:
                return parse_app_id(variable["value"], "organization variable"), "organization variable"
    return None, None


def gather_facts(gh: Gh, owner: str, repo: Mapping[str, Any], is_org: bool, bot_app_override: int | None) -> RepoFacts:
    """Read the repo's workflows, Actions policies, rulesets, classic branch protection, and bot app ID."""
    base = f"/repos/{owner}/{repo['name']}"
    bot_app_id, bot_app_source = bot_app(gh, base, is_org, bot_app_override)
    try:
        entries = gh.api("GET", f"{base}/contents/.github/workflows")
        workflows = frozenset(e["name"] for e in entries)
    except GhError as err:
        if err.status != 404:
            raise
        workflows = frozenset()
    policies: dict[str, int] = {}
    if needs_event_policy(repo["private"], workflows):
        listing = gh.api("GET", f"{base}/actions/policies?has_parents=false&per_page=100")
        policies = {p["name"]: p["id"] for p in listing["policies"]}
    rulesets: dict[str, tuple[int, Mapping[str, Any]]] = {}
    try:
        summaries = gh.api("GET", f"{base}/rulesets?includes_parents=false&per_page=100", paginate=True)
    except GhError as err:
        if err.status != 403:
            raise
        return RepoFacts(
            owner,
            repo["name"],
            is_org,
            repo["private"],
            workflows,
            {},
            False,
            bot_app_id,
            False,
            bot_app_source,
            policies,
        )
    for summary in summaries:
        # The list omits rules; the single-ruleset call has them.
        rulesets[summary["name"]] = (summary["id"], gh.api("GET", f"{base}/rulesets/{summary['id']}"))
    try:
        gh.api("GET", f"{base}/branches/{repo['default_branch']}/protection")
        classic = True
    except GhError as err:
        if err.status not in {403, 404}:
            raise
        classic = False
    return RepoFacts(
        owner,
        repo["name"],
        is_org,
        repo["private"],
        workflows,
        rulesets,
        classic,
        bot_app_id,
        True,
        bot_app_source,
        policies,
    )


@dataclass(frozen=True)
class Outcome:
    repo: str
    summary: str
    error: str | None = None


def run_repo(gh: Gh, facts: RepoFacts, *, apply: bool, verbose: bool) -> list[Outcome]:
    """Run (or, without apply, print) one repo's plan. A failed call does not stop the rest."""
    outcomes = []
    for req in plan_repo(facts):
        prefix = "" if apply else "would "
        print(f"  {prefix}{req.method} {req.path}: {req.summary}")
        if verbose and req.body is not None:
            print("    " + json.dumps(req.body, indent=2).replace("\n", "\n    "))
        if not apply:
            continue
        try:
            gh.api(req.method, req.path, req.body)
            outcomes.append(Outcome(facts.name, req.summary))
        except GhError as err:
            print(f"    FAILED: {err}")
            outcomes.append(Outcome(facts.name, req.summary, str(err)))
    for note in notices(facts):
        print(f"  note: {note}")
    return outcomes


def target(gh: Gh, owner: str | None, repos: list[str]) -> tuple[str, list[str]]:
    """Return the owner and repo filter to use. Without an owner, use the repo the current directory is in."""
    if owner is not None:
        return owner, repos
    owner, here = gh.repo_here()
    return owner, repos or [here]


def main(argv: list[str] | None = None, gh: Gh | None = None) -> int:
    """Run the script; return 1 if any API call failed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "owner",
        nargs="?",
        help="GitHub user or organization; without it, the owner and repo of the current directory's git remote",
    )
    parser.add_argument("--repo", action="append", default=[], help="limit to this repo (repeatable)")
    parser.add_argument(
        "--bot-app",
        type=int,
        metavar="APP_ID",
        help=f"numeric App ID of the GitHub App allowed to create tags; overrides the {BOT_APP_VARIABLE} variable",
    )
    parser.add_argument("--apply", action="store_true", help="make the changes; without it, only read and print")
    parser.add_argument("--verbose", action="store_true", help="print each request body")
    args = parser.parse_args(argv)
    gh = gh or Gh()
    try:
        args.owner, args.repo = target(gh, args.owner, args.repo)
    except GhError as err:
        print(err)
        return 1

    is_org = owner_is_org(gh, args.owner)
    repos = list_repos(gh, args.owner, is_org)
    if args.repo:
        repos = [r for r in repos if r["name"] in set(args.repo)]
        missing = set(args.repo) - {r["name"] for r in repos}
        if missing:
            print(f"not in scope (archived, a fork, private on a user account, or absent): {sorted(missing)}")

    outcomes: list[Outcome] = []
    if is_org:
        req = Request(
            "PUT",
            f"/orgs/{args.owner}/actions/permissions/workflow",
            "org: read-only GITHUB_TOKEN, Actions may approve PRs",
            {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": True},
        )
        print(f"{args.owner} (organization)\n  {'' if args.apply else 'would '}{req.method} {req.path}: {req.summary}")
        if args.apply:
            try:
                gh.api(req.method, req.path, req.body)
                outcomes.append(Outcome(args.owner, req.summary))
            except GhError as err:
                print(f"    FAILED: {err}  (needs admin:org: gh auth refresh -h github.com -s admin:org)")
                outcomes.append(Outcome(args.owner, req.summary, str(err)))

    for repo in repos:
        print(f"{args.owner}/{repo['name']}{' (private)' if repo['private'] else ''}")
        try:
            facts = gather_facts(gh, args.owner, repo, is_org, args.bot_app)
        except GhError as err:
            print(f"  FAILED to read repo: {err}")
            outcomes.append(Outcome(repo["name"], "read repo", str(err)))
            continue
        outcomes += run_repo(gh, facts, apply=args.apply, verbose=args.verbose)

    failed = [o for o in outcomes if o.error]
    if failed:
        print(f"\n{len(failed)} call(s) failed:")
        for o in failed:
            print(f"  {o.repo}: {o.summary}: {o.error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
