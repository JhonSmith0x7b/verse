"""A fresh install follows Verse main. Explicit channels and existing origins keep their source.

Git URL rewrites serve the selected repository locally. The stubbed release lookup records
the GitHub project it was asked about, including when the repository is a fork.
"""
from pathlib import Path
import os
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
OFFICIAL = "NousResearch/hermes-agent"
VERSE = "JhonSmith0x7b/verse"

pytestmark = pytest.mark.platforms("posix")


def _git(cwd, *args, env=None):
    return subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        cwd=cwd, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env,
    ).stdout.strip()


@pytest.mark.parametrize("repo,side,start,args,tagged,lands", [
    (VERSE, False, None, [], True, "tip"),
    (VERSE, False, None, ["--channel", "stable"], True, "release"),
    ("Other/agent", False, "before", ["--channel", "stable"], True, "release"),
    (OFFICIAL, False, None, [], True, "release"),                 # fresh install: the release, not main's tip
    (OFFICIAL, False, None, ["--channel", "main"], True, "tip"),  # explicit opt-out: main's tip
    (OFFICIAL, False, "before", [], True, "release"),             # rerun behind the release: moves forward to it
    (OFFICIAL, False, "tip", [], True, "tip"),                    # rerun already containing it: never moves back
    (OFFICIAL, False, None, [], False, None),                     # release tag unreachable: fail, publish nothing
    (OFFICIAL, False, "before", [], False, "before"),             # ... a rerun keeps its checkout instead
    # The release cut on a release branch, main past the fork point (v0.22.2's shape): main moves
    # back only through `hermes update`, whose downgrade guard the installer cannot run.
    (OFFICIAL, True, "tip", [], True, "tip"),
    (OFFICIAL, True, "tip", ["--channel", "stable"], True, "tip"),
    (OFFICIAL, True, "before", [], True, "release"),
])
def test_install_lands_on_the_latest_stable_release(tmp_path, repo, side, start, args, tagged, lands):
    origin, home, bin_dir = tmp_path / "origin", tmp_path / "home", tmp_path / "bin"
    install = home / ".hermes" / "hermes-agent"
    for d in (origin, home, bin_dir):
        d.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "before")
    if side:
        _git(origin, "checkout", "-q", "-b", "release/1.2")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "release")
    commits = {"before": _git(origin, "rev-parse", "HEAD~1"), "release": _git(origin, "rev-parse", "HEAD")}
    if tagged:
        _git(origin, "tag", "-a", "v1.2.3", "-m", "release")
    _git(origin, "checkout", "-q", "main")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "newer")
    commits["tip"] = _git(origin, "rev-parse", "HEAD")
    url = f"https://github.com/{repo}.git" if repo in (OFFICIAL, VERSE) else f"git@github.com:{repo}.git"
    (home / ".gitconfig").write_text(f'[url "file://{origin}"]\n  insteadOf = {url}\n', encoding="utf-8")
    (bin_dir / "curl").write_text(
        '#!/bin/sh\nfor arg do :; done\necho "$arg" >> "$HOME/lookup"\n'
        'case "$*" in *api.github.com*) printf \'{\\n  "tag_name": "v1.2.3",\\n}\\n\';; *) exit 22;; esac\n',
        encoding="utf-8")
    (bin_dir / "curl").chmod(0o755)
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(home), "NO_COLOR": "1",
           "GIT_CONFIG_NOSYSTEM": "1"}
    env["GIT_ALLOW_PROTOCOL"] = "file"
    if not start and repo != VERSE:
        env["HERMES_REPO_URL"] = url
    if start:
        install.parent.mkdir(parents=True)
        _git(tmp_path, "clone", "-q", url, str(install), env=env)
        _git(install, "checkout", "-q", "--detach", commits[start])

    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "install.sh"), "--stage", "repository", "--dir", str(install),
         "--hermes-home", str(home / ".hermes"), "--non-interactive", *args],
        check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, env=env,
    )

    lookup = home / "lookup"
    if args == ["--channel", "stable"] or (not args and repo == OFFICIAL):
        assert lookup.read_text().splitlines() == [f"https://api.github.com/repos/{repo}/releases/latest"]
    else:
        assert not lookup.exists()
    if lands is None:
        assert result.returncode != 0 and not install.exists(), result.stdout + result.stderr
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(install, "config", "--get", "remote.origin.url", env=env) == url
    assert _git(install, "rev-parse", "HEAD") == commits[lands], result.stdout + result.stderr
    assert _git(install, "status", "--porcelain") == "", result.stdout + result.stderr
