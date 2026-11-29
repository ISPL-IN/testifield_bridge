"""Whether a closed pull request releases the bridge, and as which tag.

tag-release.yml runs this when a pull request is closed. It tags vX.Y.Z on the
pull request's head commit (the commit testifield pins in bridge.commit, not
the merge commit) only when every one of these holds; otherwise it says why
and nothing is tagged:

- the pull request was merged into main from this repository's own branch
  release/X.Y.Z (never a fork);
- the approver's latest review that decides anything is an approval of that
  head commit (a later "changes requested", or an approval of an older
  commit, is no approval);
- testifield_bridge/__init__.py at that commit says __version__ = "X.Y.Z";
- no tag vX.Y.Z exists yet (a tag is never moved).

    python3 -B -I release_decision.py EVENT REVIEWS TAGS INIT
EVENT is the pull_request event's JSON; REVIEWS one review per line (JSON);
TAGS one tag ref per line (refs/tags/...); INIT the head's __init__.py. On a
release it prints "tag=vX.Y.Z" and "sha=<head commit>" and exits 0; otherwise
it prints the reason on stderr and exits 1.
"""
import json, re, sys

APPROVER = "inovitsolutions"
DECIDING = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}


def decide(event, reviews, tags, init_text):
    """(tag, sha) to make, or raise ValueError naming why not."""
    pr = event.get("pull_request") or {}
    if not pr.get("merged"):
        raise ValueError("the pull request was closed without merging")
    repo = (event.get("repository") or {}).get("full_name")
    head = pr.get("head") or {}
    if (head.get("repo") or {}).get("full_name") != repo:
        raise ValueError("the head branch is not in this repository")
    if (pr.get("base") or {}).get("ref") != "main":
        raise ValueError("the pull request was not merged into main")
    m = re.fullmatch(r"release/(\d+\.\d+\.\d+)", head.get("ref") or "")
    if not m:
        raise ValueError("the head branch is not release/X.Y.Z")
    version, sha = m.group(1), head.get("sha") or ""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("the head commit is not a full commit id")

    mine = [r for r in reviews
            if (r.get("user") or {}).get("login") == APPROVER and r.get("state") in DECIDING]
    if not mine:
        raise ValueError(f"{APPROVER} has not approved the pull request")
    last = mine[-1]   # the API lists reviews oldest first
    if last.get("state") != "APPROVED":
        raise ValueError(f"{APPROVER}'s latest review is {last.get('state')}, not an approval")
    if last.get("commit_id") != sha:
        raise ValueError(f"{APPROVER} approved {last.get('commit_id')}, not the head {sha}")

    said = re.findall(r'^__version__\s*=\s*"([^"]*)"\s*$', init_text, re.M)
    if said != [version]:
        raise ValueError(f"testifield_bridge/__init__.py says {said or 'no version'}, not {version}")

    tag = "v" + version
    if "refs/tags/" + tag in tags:
        raise ValueError(f"the tag {tag} already exists; a tag is never moved")
    return tag, sha


def main(argv):
    event_path, reviews_path, tags_path, init_path = argv[1:5]
    with open(event_path) as f:
        event = json.load(f)
    with open(reviews_path) as f:
        reviews = [json.loads(line) for line in f if line.strip()]
    with open(tags_path) as f:
        tags = {line.strip() for line in f if line.strip()}
    with open(init_path) as f:
        init_text = f.read()
    try:
        tag, sha = decide(event, reviews, tags, init_text)
    except ValueError as e:
        print(f"not released: {e}", file=sys.stderr)
        return 1
    print(f"tag={tag}")
    print(f"sha={sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
