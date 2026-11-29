"""python3 -B -I -m unittest discover -s .github/scripts"""
import json, os, re, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_decision import decide

SHA = "9829323b75f7b80464fad713ffd87bcbec7fbef9"
OLD = "4475a7f" + "0" * 33
REPO = "ISPL-IN/testifield_bridge"
INIT = '__version__ = "0.1.9"\n'


def event(**pr):
    base = {"merged": True, "base": {"ref": "main"},
            "head": {"ref": "release/0.1.9", "sha": SHA, "repo": {"full_name": REPO}}}
    base.update(pr)
    return {"repository": {"full_name": REPO}, "pull_request": base}


def review(state="APPROVED", login="inovitsolutions", commit=SHA):
    return {"user": {"login": login}, "state": state, "commit_id": commit}


class Decide(unittest.TestCase):
    def refused(self, why, ev=None, reviews=None, tags=(), init=INIT):
        with self.assertRaises(ValueError) as e:
            decide(ev or event(), [review()] if reviews is None else reviews, set(tags), init)
        self.assertIn(why, str(e.exception))

    def test_an_approved_merged_release_is_tagged_on_its_head(self):
        self.assertEqual(decide(event(), [review()], set(), INIT), ("v0.1.9", SHA))

    def test_a_comment_after_the_approval_does_not_undo_it(self):
        self.assertEqual(decide(event(), [review(), review("COMMENTED", commit=OLD)], set(), INIT)[0], "v0.1.9")

    def test_closed_without_merging(self):
        self.refused("without merging", event(merged=False))

    def test_a_fork(self):
        self.refused("not in this repository",
                     event(head={"ref": "release/0.1.9", "sha": SHA, "repo": {"full_name": "someone/testifield_bridge"}}))

    def test_not_into_main(self):
        self.refused("not merged into main", event(base={"ref": "release/0.1.8"}))

    def test_not_a_release_branch(self):
        for ref in ("main", "release/0.1", "release/0.1.9-rc1", "xrelease/0.1.9", "release/0.1.9/x"):
            self.refused("not release/X.Y.Z", event(head={"ref": ref, "sha": SHA, "repo": {"full_name": REPO}}))

    def test_no_approval(self):
        self.refused("has not approved", reviews=[])
        self.refused("has not approved", reviews=[review(login="claude[bot]"), review("COMMENTED")])

    def test_changes_requested_after_the_approval(self):
        self.refused("CHANGES_REQUESTED", reviews=[review(), review("CHANGES_REQUESTED")])

    def test_a_dismissed_approval(self):
        self.refused("DISMISSED", reviews=[review(), review("DISMISSED")])

    def test_an_approval_of_an_older_commit(self):
        self.refused("not the head", reviews=[review(commit=OLD)])

    def test_the_version_must_match_the_branch(self):
        self.refused("not 0.1.9", init='__version__ = "0.1.8"\n')
        self.refused("no version", init="")
        self.refused("not 0.1.9", init='__version__ = "0.1.9"\n__version__ = "0.2.0"\n')

    def test_an_existing_tag_is_never_moved(self):
        self.refused("already exists", tags=["refs/tags/v0.1.9"])

    def test_a_tag_that_only_ends_in_the_name_is_not_the_tag(self):
        self.assertEqual(decide(event(), [review()], {"refs/tags/x/v0.1.9"}, INIT)[0], "v0.1.9")


class Script(unittest.TestCase):
    def run_it(self, reviews):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, text in (("event", json.dumps(event())),
                               ("reviews", "\n".join(json.dumps(r) for r in reviews)),
                               ("tags", "refs/tags/v0.1.8\n"), ("init", INIT)):
                p = os.path.join(d, name)
                with open(p, "w") as f:
                    f.write(text)
                paths.append(p)
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "release_decision.py")
            return subprocess.run([sys.executable, "-I", script, *paths], capture_output=True, text=True)

    def test_prints_the_tag_and_the_commit(self):
        r = self.run_it([review()])
        self.assertEqual((r.returncode, r.stdout), (0, f"tag=v0.1.9\nsha={SHA}\n"))

    def test_a_refusal_exits_1_and_says_why(self):
        r = self.run_it([])
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("not released: inovitsolutions has not approved", r.stderr)


class Workflow(unittest.TestCase):
    """tag-release.yml runs main's decision script, from a checkout pinned to a commit (#216)."""
    def setUp(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "workflows", "tag-release.yml")) as f:
            self.yml = f.read()

    def test_the_decision_script_is_main_just_before_the_merge(self):
        # a release PR that edits release_decision.py must not decide its own release with the edit;
        # and base.sha can lag behind main, so the script is the merge commit's first parent's (#220 review)
        self.assertEqual(len(re.findall(r"uses: actions/checkout@", self.yml)), 1, "one checkout")
        self.assertRegex(self.yml, r"ref: \$\{\{ github\.event\.pull_request\.merge_commit_sha \}\}\n\s+fetch-depth: 2")
        self.assertNotIn("base.sha", self.yml)
        self.assertIn('git show HEAD^1:.github/scripts/release_decision.py > "$d/decide.py"', self.yml)
        runs = re.findall(r"python3 [^\n]*", self.yml)
        self.assertEqual(len(runs), 1)
        self.assertIn('"$d/decide.py"', runs[0], "the script run is the one taken from HEAD^1, not the checkout's")

    def test_every_action_is_pinned_to_a_full_commit(self):
        uses = re.findall(r"uses: (\S+)", self.yml)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"@[0-9a-f]{40}$", u)


if __name__ == "__main__":
    unittest.main()
