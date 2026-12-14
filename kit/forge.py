"""GitHub REST transport and read-only checks for the unattended delivery worker."""

import json
import re
import time
import urllib.error
import urllib.request

if __package__:
    from .chat import NoRedirect
else:
    from chat import NoRedirect


class Refused(ValueError):
    """A policy or evidence check has failed."""


class Unavailable(Exception):
    """The caller may retry a read after the requested delay."""

    def __init__(self, reason, delay=0):
        super().__init__(reason)
        self.delay = delay


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def sha(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value), "invalid commit identity")
    return value


def positive(n):
    return type(n) is int and n > 0


class GitHub:
    """All outbound URLs use the pinned repository on api.github.com."""

    def __init__(self, repo, token=None):
        self.prefix = "/repos/" + repo
        self.token = token
        self.client = urllib.request.build_opener(NoRedirect)

    def request(self, path, method="GET", data=None, optional=False):
        url = "https://api.github.com" + ("" if path == "/user" else self.prefix) + path
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2026-03-10",
            "User-Agent": "agent-maintainer",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if method != "GET":
            require(self.token, "delivery credential required")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            url, json.dumps(data).encode() if data else None, headers, method=method
        )
        try:
            with self.client.open(req, timeout=15) as response:
                raw = response.read(8_000_001)
                require(len(raw) <= 8_000_000, "oversized API response")
                require(
                    'rel="next"' not in response.headers.get("Link", "")
                    or path.startswith(("/pulls?", "/compare/")),
                    "incomplete evidence page",
                )
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            with exc:
                if optional and exc.code == 404 and method == "GET":
                    return None
                reason = f"GitHub HTTP {exc.code}"
                if exc.code in (429, 403) or exc.code >= 500 or exc.code == 408:
                    delay = 60 if exc.code in (403, 429) else 0
                    retry = exc.headers.get("Retry-After", "")
                    reset = exc.headers.get("X-RateLimit-Reset", "")
                    if retry.isdigit():
                        delay = max(delay, int(retry))
                    if reset.isdigit() and exc.headers.get("X-RateLimit-Remaining") == "0":
                        delay = max(delay, int(reset) - int(time.time()) + 1)
                    raise Unavailable(reason, delay) from None
                raise Refused(reason) from None
        except (OSError, ValueError) as exc:
            if isinstance(exc, Refused):
                raise
            raise Unavailable("transport or response error") from None


def eligible(pr, policy):
    return (
        pr["state"] == "open"
        and pr["draft"] is False
        and pr["user"]["id"] in policy["author_ids"]
        and policy["label"] in {label["name"] for label in pr["labels"]}
        and pr["base"]["ref"] == policy["base"]
        and all(
            pr[side]["repo"]
            and pr[side]["repo"]["id"] == policy["repository_id"]
            and pr[side]["repo"]["full_name"].lower() == policy["repository"].lower()
            for side in ("base", "head")
        )
    )


def protected_tip(api, policy):
    branch = api.request("/branches/" + policy["base"])
    require(branch["protected"] is True and branch["name"] == policy["base"], "protected base required")
    return sha(branch["commit"]["sha"])


def successful(api, commit, expected):
    data = api.request(f"/commits/{sha(commit)}/check-runs?filter=latest&per_page=100")
    rows = data["check_runs"]
    require(data["total_count"] == len(rows) <= 100, "incomplete CI evidence")
    ids = []
    for name, app in expected.items():
        matches = [r for r in rows if r["name"] == name and (r.get("app") or {}).get("id") == app]
        if len(matches) != 1:
            return None
        check = matches[0]
        if (
            check["head_sha"] != commit
            or check["status"] != "completed"
            or check["conclusion"] != "success"
            or not positive(check["id"])
        ):
            return None
        ids.append(check["id"])
    return ids


def approval(api, policy, number, author, head):
    latest = {}
    for review in api.request(f"/pulls/{number}/reviews?per_page=100"):
        actor = (review.get("user") or {}).get("id")
        if review["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest[actor] = review
    require(not any(r["state"] == "CHANGES_REQUESTED" for r in latest.values()), "changes requested")
    for actor, review in latest.items():
        if (
            actor in policy["reviewer_ids"]
            and actor not in (author, policy["publisher_id"])
            and review["state"] == "APPROVED"
            and review["commit_id"] == head
            and positive(review["id"])
        ):
            return {"review_id": review["id"], "reviewer_id": actor}
    raise Refused("no independent approval on this head")


def inspect_pr(api, policy, number):
    """Check a bounded, current PR without checking out or executing its source."""
    path = f"/pulls/{number}"
    pr = api.request(path)
    require(pr["number"] == number and eligible(pr, policy), "PR outside policy")
    base, head = sha(pr["base"]["sha"]), sha(pr["head"]["sha"])
    require(pr["mergeable"] is True and pr["mergeable_state"] == "clean", "merge not ready")
    require(0 < pr["changed_files"] <= policy["max_files"], "file budget")
    require(0 < pr["additions"] + pr["deletions"] <= policy["max_lines"], "line budget")
    files = api.request(path + "/files?per_page=100")
    require(
        len(files) == pr["changed_files"]
        and sum(f["changes"] for f in files) == pr["additions"] + pr["deletions"],
        "incomplete diff",
    )
    for f in files:
        name = f["filename"]
        parts = name.split("/")
        require(
            f["status"] in ("added", "modified")
            and f.get("patch")
            and f["changes"] > 0
            and all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", p) for p in parts)
            and name.startswith(tuple(policy["paths"]))
            and not any(
                p.lower() in {"agents.md", "claude.md", "gemini.md", "codeowners"} for p in parts
            ),
            "file outside policy or unreadable diff",
        )
    comparison = api.request(f"/compare/{base}...{head}?per_page=1")
    require(
        comparison["merge_base_commit"]["sha"] == base and comparison["status"] == "ahead",
        "rebase and review again",
    )
    checks = successful(api, head, policy["checks"])
    require(checks, "head CI missing, pending or failed")
    evidence = approval(api, policy, number, pr["user"]["id"], head)
    latest = api.request(path)
    require(
        eligible(latest, policy)
        and latest["number"] == number
        and latest["head"]["sha"] == head
        and latest["base"]["sha"] == base
        and latest["mergeable"] is True
        and latest["mergeable_state"] == "clean"
        and protected_tip(api, policy) == base,
        "PR changed during review",
    )
    return dict(
        evidence,
        number=number,
        head=head,
        base=base,
        checks=checks,
        author_id=pr["user"]["id"],
        files=len(files),
    )
