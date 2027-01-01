"""Additional offline independence check for codex/ PRs. Never writes a verdict."""
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ops"))
import verdict


def require(value, reason):
    if not value:
        raise ValueError(reason)


def identity(record):
    value = record["conversation"]
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+", value),
            "conversation missing or ambiguous")
    return value.casefold()


def check(data):
    pr, comments = data["pr"], data["comments"]
    branch, target = pr["head"]["ref"], pr["head"]["sha"]
    repo = pr["base"]["repo"]["full_name"]
    require(repo and repo == pr["head"]["repo"]["full_name"], "fork or missing origin")
    require(branch.startswith("codex/") and data["files"], "not a Codex change or missing files")
    require(isinstance(data["files"],list) and all(isinstance(f,str) and f.strip()
            for f in data["files"]), "invalid files")
    require(isinstance(pr.get("labels"),list), "missing labels")
    for comment in comments:
        require(all(isinstance(comment.get(k),str) and comment[k].strip()
                    for k in ("created_at","updated_at")), "missing comment timestamps")
    writer = data["writer"]
    require((writer["engine"], writer["repo"], writer["branch"], writer["commit"]) ==
            ("codex", repo, branch, target), "writer mismatch")

    # Preserve old negatives. Only an exact current V header is eligible for a positive result.
    ok_comments = [c for c in comments if c.get("author_association") in verdict.TRUSTED
                   and verdict.word(c.get("body", "")) == "ok"]
    require(ok_comments, "no current V verdict")
    for item in ok_comments:
        require(item["body"].lstrip().startswith("【V 検証】"), "ambiguous positive attribution")
    review = verdict.last_verdict(comments, "【V 検証】")
    require(review and verdict.word(review["body"]) == "ok" and not verdict.edited(review),
            "missing or edited V verdict")
    author = data["reviewer"]
    require((author["engine"], author["comment"], author["repo"], author["target"]) ==
            ("claude", review["id"], repo, target), "review origin mismatch")
    conversations = {identity(writer), identity(author)}
    require(len(conversations) == 2, "self review")
    result, rows = verdict.weighed(review["body"], verdict.DESK.team.verdicts)
    require(result == "ok" and rows, "independent result required")
    evidence = data["evidence"]
    require({name for name, _, _ in rows} == set(evidence), "wrong evidence set")
    branches, commits = {branch}, {target}
    files = {}
    for name, path, sha in rows:
        row = evidence[name]
        require(re.fullmatch("[a-f0-9]{40}", sha) and sha not in commits, "shared or short commit")
        require((row["engine"], row["repo"], row["target"], row["path"], row["commit"]) ==
                ("claude", repo, target, path, sha), "unbound result")
        require(identity(row) not in conversations, "shared conversation")
        require(row["branch"] not in branches, "shared branch")
        for field, key in (("副", "agent"), ("枝", "branch")):
            matches = verdict.FIELD[field].findall(row["text"])
            require(len(matches) == 1 and matches[0].strip().strip("`").strip() == row[key],
                    "inconsistent result provenance")
        conversations.add(identity(row))
        branches.add(row["branch"])
        commits.add(sha)
        files[path, sha] = row["text"]

    def compare(base, sha):
        return data["comparisons"][base][sha]

    ok, _ = verdict.judge(pr, comments, files=data["files"], min_len=40, env={},
                          reader=(lambda path, sha: files[path, sha], compare))
    require(ok, "existing verdict rejected")


def main():
    try:
        check(json.load(sys.stdin))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        print("HOLD: missing, untrusted or dependent review")
        return 1
    print("Independent evidence matched (offline only, no approval)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
