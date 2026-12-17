#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8.0"]
# ///
"""Tests for `scripts/github_settings.py`.

The policy functions are pure and tested directly. The orchestration runs against `FakeGh`, which
answers from a table of canned responses and records every call, so no test touches GitHub.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "github_settings.py"
_spec = importlib.util.spec_from_file_location("github_settings", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
gs = importlib.util.module_from_spec(_spec)
# `@dataclass` resolves annotations through sys.modules, so register before exec.
sys.modules["github_settings"] = gs
_spec.loader.exec_module(gs)


def facts(**overrides: Any) -> Any:
    base = {
        "owner": "o",
        "name": "r",
        "owner_is_org": False,
        "private": False,
        "workflows": frozenset(),
        "rulesets": {},
        "classic_protection": False,
        "bot_app_id": 42,
    }
    return gs.RepoFacts(**(base | overrides))


def rule(ruleset: dict[str, Any], rule_type: str) -> dict[str, Any] | None:
    return next((r for r in ruleset["rules"] if r["type"] == rule_type), None)


# --- Policy -------------------------------------------------------------------------------------


def test_user_branch_ruleset_lets_admin_bypass_always_and_needs_no_approval() -> None:
    ruleset = gs.branch_ruleset(owner_is_org=False, checks=[])
    assert ruleset["bypass_actors"] == [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
    pr = rule(ruleset, "pull_request")["parameters"]
    assert pr["required_approving_review_count"] == 0
    assert pr["required_review_thread_resolution"] is False
    assert pr["dismiss_stale_reviews_on_push"] is False
    assert pr["allowed_merge_methods"] == ["squash"]
    assert {"deletion", "non_fast_forward", "required_linear_history", "required_signatures"} <= {
        r["type"] for r in ruleset["rules"]
    }


def test_org_branch_ruleset_lets_admin_bypass_only_through_a_pr_and_needs_one_approval() -> None:
    ruleset = gs.branch_ruleset(owner_is_org=True, checks=[])
    assert ruleset["bypass_actors"][0]["bypass_mode"] == "pull_request"
    pr = rule(ruleset, "pull_request")["parameters"]
    assert pr["required_approving_review_count"] == 1
    assert pr["required_review_thread_resolution"] is True
    # A push after approval must not keep the approval, or a collaborator could add unreviewed
    # commits to an approved Renovate PR.
    assert pr["dismiss_stale_reviews_on_push"] is True


def test_no_checks_means_no_status_check_rule() -> None:
    assert rule(gs.branch_ruleset(owner_is_org=False, checks=[]), "required_status_checks") is None


def test_checks_are_pinned_to_github_actions() -> None:
    checks = rule(gs.branch_ruleset(owner_is_org=False, checks=["prek"]), "required_status_checks")
    assert checks["parameters"]["required_status_checks"] == [{"context": "prek", "integration_id": 15368}]


@pytest.mark.parametrize(
    ("workflows", "current", "expected"),
    [
        ({"prek.yaml", "pr-title.yaml"}, [], ["pr-title", "prek"]),
        ({"prek.yaml", "renovate.yaml", "ci.yaml"}, [], ["prek"]),
        (set(), ["build"], ["build"]),  # a check the owner added by hand survives a rerun
        ({"prek.yaml"}, ["prek", "build"], ["build", "prek"]),
    ],
)
def test_required_checks(workflows: set[str], current: list[str], expected: list[str]) -> None:
    assert gs.required_checks(workflows, current) == expected


def test_existing_checks_reads_contexts_from_a_ruleset() -> None:
    ruleset = gs.branch_ruleset(owner_is_org=False, checks=["prek", "build"])
    assert gs.existing_checks(ruleset) == ["prek", "build"]
    assert gs.existing_checks(None) == []


def test_tag_ruleset_lets_the_bot_app_create_tags() -> None:
    bypass = gs.tag_ruleset(42)["bypass_actors"]
    assert {"actor_id": 42, "actor_type": "Integration", "bypass_mode": "always"} in bypass
    assert len(gs.tag_ruleset(None)["bypass_actors"]) == 1


def test_private_repo_settings_skip_paid_secret_scanning() -> None:
    assert "security_and_analysis" in gs.repo_settings(private=False)
    assert "security_and_analysis" not in gs.repo_settings(private=True)
    assert gs.repo_settings(private=False)["allow_rebase_merge"] is False


def test_repo_settings_restrict_new_prs_to_collaborators() -> None:
    for private in (False, True):
        assert gs.repo_settings(private=private)["pull_request_creation_policy"] == "collaborators_only"


def test_plan_updates_a_ruleset_with_the_same_name_and_creates_a_missing_one() -> None:
    plan = gs.plan_repo(facts(rulesets={gs.BRANCH_RULESET: (7, {"rules": []})}))
    by_summary = {r.summary.split(";")[0]: r for r in plan}
    assert by_summary[f"update ruleset '{gs.BRANCH_RULESET}'"].path == "/repos/o/r/rulesets/7"
    assert by_summary[f"create ruleset '{gs.TAG_RULESET}'"].method == "POST"


def test_plan_lets_actions_approve_prs_for_users_and_orgs() -> None:
    def approve(f: Any) -> bool:
        req = next(r for r in gs.plan_repo(f) if r.path.endswith("/actions/permissions/workflow"))
        return req.body["can_approve_pull_request_reviews"]

    assert approve(facts(owner_is_org=True)) is True
    assert approve(facts(owner_is_org=False)) is True


def test_plan_keeps_dependabot_alerts_and_turns_off_its_security_update_prs() -> None:
    for f in (facts(), facts(private=True), facts(owner_is_org=True)):
        calls = {(r.method, r.path) for r in gs.plan_repo(f)}
        assert ("PUT", "/repos/o/r/vulnerability-alerts") in calls
        assert ("DELETE", "/repos/o/r/automated-security-fixes") in calls


def test_plan_skips_rulesets_and_reporting_where_github_refuses_them() -> None:
    plan = gs.plan_repo(facts(private=True, rulesets_available=False))
    paths = [r.path for r in plan]
    assert not any("rulesets" in p for p in paths)
    assert not any("private-vulnerability-reporting" in p for p in paths)
    assert any("vulnerability-alerts" in p for p in paths)


def policy_requests(f: Any) -> list[Any]:
    return [r for r in gs.plan_repo(f) if "/actions/policies" in r.path]


def test_event_policy_allows_only_pull_request_target_for_only_the_approval_workflow() -> None:
    policy = gs.event_policy()
    assert policy["conditions"]["workflow_path"] == {
        "include": [".github/workflows/renovate-approve.yaml"],
        "exclude": [],
    }
    assert policy["rules"] == [
        {"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}
    ]
    assert policy["enforcement"] == "active"


@pytest.mark.parametrize("owner_is_org", [True, False])
def test_plan_adds_the_event_policy_only_to_public_repos_with_the_approval_workflow(owner_is_org: bool) -> None:
    workflows = frozenset({"renovate-approve.yaml"})
    [req] = policy_requests(facts(owner_is_org=owner_is_org, workflows=workflows))
    assert (req.method, req.path) == ("POST", "/repos/o/r/actions/policies")
    assert req.body["name"] == gs.EVENT_POLICY
    assert policy_requests(facts(owner_is_org=owner_is_org, private=True, workflows=workflows)) == []
    assert policy_requests(facts(owner_is_org=owner_is_org, workflows=frozenset({"prek.yaml"}))) == []


def test_plan_updates_an_event_policy_with_the_same_name() -> None:
    f = facts(owner_is_org=True, workflows=frozenset({"renovate-approve.yaml"}), policies={gs.EVENT_POLICY: 9})
    [req] = policy_requests(f)
    assert (req.method, req.path) == ("PUT", "/repos/o/r/actions/policies/9")


def test_notices_report_rulesets_and_protection_left_alone() -> None:
    notes = gs.notices(facts(rulesets={"main": (3, {})}, classic_protection=True, bot_app_id=None))
    assert any("'main'" in n for n in notes)
    assert any("classic branch protection" in n for n in notes)
    assert any("--bot-app" in n for n in notes)


# --- Orchestration ------------------------------------------------------------------------------


class FakeGh(gs.Gh):
    """Answers from `responses`, keyed by (method, path). A GhError value is raised."""

    def __init__(self, responses: dict[tuple[str, str], Any], here: tuple[str, str] | None = ("o", "a")) -> None:
        super().__init__()
        self.responses = responses
        self.here = here

    def repo_here(self) -> tuple[str, str]:
        if self.here is None:
            raise gs.GhError(None, "no OWNER given, and no GitHub repo found here: not a git repository")
        return self.here

    def api(self, method: str, path: str, body: Any = None, *, paginate: bool = False) -> Any:
        self.calls.append((method, path))
        value = self.responses.get((method, path))
        if isinstance(value, gs.GhError):
            raise value
        return value


def repo_json(name: str, **overrides: Any) -> dict[str, Any]:
    return {"name": name, "archived": False, "fork": False, "private": False, "default_branch": "main"} | overrides


def account(owner_type: str, repos: list[dict[str, Any]]) -> dict[tuple[str, str], Any]:
    owner = "o"
    list_path = (
        f"/orgs/{owner}/repos?type=all&per_page=100"
        if owner_type == "Organization"
        else f"/users/{owner}/repos?type=owner&per_page=100"
    )
    responses: dict[tuple[str, str], Any] = {
        ("GET", f"/users/{owner}"): {"type": owner_type},
        ("GET", list_path): repos,
    }
    for r in repos:
        base = f"/repos/{owner}/{r['name']}"
        responses[("GET", f"{base}/actions/variables/BOT_APP_ID")] = gs.GhError(404, "Not Found")
        responses[("GET", f"{base}/actions/organization-variables?per_page=30")] = {"total_count": 0, "variables": []}
        responses[("GET", f"{base}/contents/.github/workflows")] = [{"name": "prek.yaml"}]
        responses[("GET", f"{base}/rulesets?includes_parents=false&per_page=100")] = []
        responses[("GET", f"{base}/branches/main/protection")] = gs.GhError(404, "Branch not protected")
    return responses


def test_list_repos_keeps_active_repos_and_drops_a_users_private_ones() -> None:
    repos = [
        repo_json("keep"),
        repo_json("archived", archived=True),
        repo_json("fork", fork=True),
        repo_json("private", private=True),
    ]
    assert [r["name"] for r in gs.list_repos(FakeGh(account("User", repos)), "o", is_org=False)] == ["keep"]
    org = FakeGh(account("Organization", repos))
    assert [r["name"] for r in gs.list_repos(org, "o", is_org=True)] == ["keep", "private"]


def test_dry_run_makes_no_changes(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh(account("Organization", [repo_json("a"), repo_json("b")]))
    assert gs.main(["o", "--bot-app", "42"], gh=gh) == 0
    assert all(method == "GET" for method, _ in gh.calls)
    assert "would POST /repos/o/a/rulesets" in capsys.readouterr().out


def test_apply_continues_past_a_failed_call_and_exits_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    responses = account("User", [repo_json("a"), repo_json("b")])
    responses[("PATCH", "/repos/o/a")] = gs.GhError(422, "Validation Failed")
    gh = FakeGh(responses)
    assert gs.main(["o", "--bot-app", "42", "--apply"], gh=gh) == 1
    assert ("PATCH", "/repos/o/b") in gh.calls
    assert ("POST", "/repos/o/a/rulesets") in gh.calls  # a's later calls still ran
    assert "1 call(s) failed" in capsys.readouterr().out


def test_rulesets_refused_on_a_private_org_repo_still_applies_its_other_settings() -> None:
    responses = account("Organization", [repo_json("secret", private=True)])
    responses[("GET", "/repos/o/secret/rulesets?includes_parents=false&per_page=100")] = gs.GhError(403, "Upgrade")
    gh = FakeGh(responses)
    assert gs.main(["o", "--apply"], gh=gh) == 0
    assert ("PATCH", "/repos/o/secret") in gh.calls
    assert not any("rulesets" in path for method, path in gh.calls if method != "GET")


def test_apply_reads_policies_by_name_and_updates_the_event_policy() -> None:
    responses = account("Organization", [repo_json("a")])
    responses[("GET", "/repos/o/a/contents/.github/workflows")] = [{"name": "renovate-approve.yaml"}]
    responses[("GET", "/repos/o/a/actions/policies?has_parents=false&per_page=100")] = {
        "total_count": 2,
        "policies": [{"id": 3, "name": "other"}, {"id": 9, "name": gs.EVENT_POLICY}],
    }
    gh = FakeGh(responses)
    assert gs.main(["o", "--apply"], gh=gh) == 0
    assert ("PUT", "/repos/o/a/actions/policies/9") in gh.calls


def test_repos_without_the_approval_workflow_never_read_policies() -> None:
    gh = FakeGh(account("Organization", [repo_json("a")]))
    assert gs.main(["o", "--apply"], gh=gh) == 0
    assert not any("/actions/policies" in path for _, path in gh.calls)


def run_apply(responses: dict[tuple[str, str], Any], *argv: str) -> list[int]:
    """Run --apply on repo a and return the app IDs the tag ruleset lets bypass it."""
    posted: list[Any] = []

    class Recording(FakeGh):
        def api(self, method: str, path: str, body: Any = None, *, paginate: bool = False) -> Any:
            if method == "POST" and body and body.get("name") == gs.TAG_RULESET:
                posted.append(body)
            return super().api(method, path, body, paginate=paginate)

    assert gs.main(["o", "--apply", *argv], gh=Recording(responses)) == 0
    return [a["actor_id"] for a in posted[0]["bypass_actors"] if a["actor_type"] == "Integration"]


@pytest.mark.parametrize("owner_type", ["User", "Organization"])
def test_bot_app_comes_from_the_repo_variable(owner_type: str) -> None:
    responses = account(owner_type, [repo_json("a")])
    responses[("GET", "/repos/o/a/actions/variables/BOT_APP_ID")] = {"name": "BOT_APP_ID", "value": "7"}
    assert run_apply(responses) == [7]


def test_bot_app_falls_back_to_the_organization_variable() -> None:
    responses = account("Organization", [repo_json("a")])
    responses[("GET", "/repos/o/a/actions/organization-variables?per_page=30")] = {
        "total_count": 2,
        "variables": [{"name": "OTHER", "value": "1"}, {"name": "BOT_APP_ID", "value": "8"}],
    }
    assert run_apply(responses) == [8]


def test_bot_app_flag_overrides_the_variables(capsys: pytest.CaptureFixture[str]) -> None:
    responses = account("Organization", [repo_json("a")])
    responses[("GET", "/repos/o/a/actions/variables/BOT_APP_ID")] = {"name": "BOT_APP_ID", "value": "7"}
    assert run_apply(responses, "--bot-app", "42") == [42]
    assert "app 42 (--bot-app)" in capsys.readouterr().out


def test_no_bot_app_leaves_tags_to_admins(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_apply(account("User", [repo_json("a")])) == []
    assert "no BOT_APP_ID variable and no --bot-app" in capsys.readouterr().out


def test_a_bot_app_variable_that_is_not_a_number_fails_that_repo(capsys: pytest.CaptureFixture[str]) -> None:
    responses = account("User", [repo_json("a"), repo_json("b")])
    responses[("GET", "/repos/o/a/actions/variables/BOT_APP_ID")] = {"name": "BOT_APP_ID", "value": "my-bot"}
    gh = FakeGh(responses)
    assert gs.main(["o", "--apply"], gh=gh) == 1
    assert not any(path.startswith("/repos/o/a") for method, path in gh.calls if method != "GET")
    assert ("PATCH", "/repos/o/b") in gh.calls
    assert "not the app's numeric App ID" in capsys.readouterr().out


def test_bot_app_flag_takes_only_a_number() -> None:
    with pytest.raises(SystemExit):
        gs.main(["o", "--bot-app", "my-bot"], gh=FakeGh(account("User", [])))


def test_without_owner_it_works_on_the_repo_in_the_current_directory(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh(account("User", [repo_json("a"), repo_json("b")]), here=("o", "a"))
    assert gs.main([], gh=gh) == 0
    out = capsys.readouterr().out
    assert "o/a" in out
    assert "o/b" not in out


def test_without_owner_outside_a_repo_it_stops(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh(account("User", [repo_json("a")]), here=None)
    assert gs.main([], gh=gh) == 1
    assert gh.calls == []
    assert "no OWNER given" in capsys.readouterr().out


def test_repo_filter_reports_names_out_of_scope(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh(account("User", [repo_json("a"), repo_json("b")]))
    gs.main(["o", "--repo", "a", "--repo", "missing"], gh=gh)
    out = capsys.readouterr().out
    assert "o/a" in out
    assert "o/b" not in out
    assert "['missing']" in out


# --- gh wrapper ---------------------------------------------------------------------------------


def completed(returncode: int, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def test_gh_api_flattens_slurped_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: completed(0, json.dumps([[1, 2], [3]])))
    assert gs.Gh().api("GET", "/x", paginate=True) == [1, 2, 3]


def test_gh_api_reads_the_status_from_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: completed(1, "{}", "gh: Not Found (HTTP 404)"))
    with pytest.raises(gs.GhError) as err:
        gs.Gh().api("GET", "/x")
    assert err.value.status == 404


def test_repo_here_reads_owner_and_name_from_gh_repo_view(monkeypatch: pytest.MonkeyPatch) -> None:
    out = '{"name": "homelab", "owner": {"id": "x", "login": "ahgraber"}}'
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: completed(0, out))
    assert gs.Gh().repo_here() == ("ahgraber", "homelab")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: completed(1, "", "not a git repository"))
    with pytest.raises(gs.GhError, match="not a git repository"):
        gs.Gh().repo_here()


def test_gh_api_sends_the_body_on_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen["args"], seen["input"] = args, kwargs["input"]
        return completed(0, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert gs.Gh().api("PUT", "/x", {"a": 1}) is None
    assert seen["args"][-2:] == ["--input", "-"]
    assert json.loads(seen["input"]) == {"a": 1}


def test_gh_api_sends_the_pinned_api_version(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen["args"] = args
        return completed(0, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    gs.Gh().api("DELETE", "/x")
    assert f"X-GitHub-Api-Version: {gs.API_VERSION}" in seen["args"]
    assert gs.API_VERSION == "2026-03-10"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
