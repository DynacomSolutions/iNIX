#!/usr/bin/env python3
"""mo-v3vqcw: succeed only when GitHub holds no release for the tag vVERSION, also no draft. Standard library only.

  GITHUB_API_URL=... GITHUB_REPOSITORY=OWNER/REPO GITHUB_TOKEN=... python3 -I scripts/release/no-release.py VERSION

A publish job that fails leaves a draft, and a draft has no tag. The release action adopts a draft of the same version with its old files and its old
commit, so new-version.sh is not enough. Only a token with `contents: write` sees drafts. Every error is a failure."""
import json, os, sys, urllib.request


def releases(api, repo, token):
    page = 1
    while True:
        q = urllib.request.Request(f"{api}/repos/{repo}/releases?per_page=100&page={page}", headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(q, timeout=60) as r: got = json.load(r)
        if not isinstance(got, list): raise ValueError("the answer is not a list of releases")
        yield from got
        if len(got) < 100: return
        page += 1


def main(argv):
    if len(argv) != 1: sys.exit(__doc__)
    tag = "v" + argv[0]; api, repo, token = (os.environ[k] for k in ("GITHUB_API_URL", "GITHUB_REPOSITORY", "GITHUB_TOKEN"))
    try: old = [r for r in releases(api, repo, token) if r["tag_name"] == tag]
    except Exception as e: sys.exit(f"cannot read the releases of {repo} ({type(e).__name__}: {e}), so {tag} may exist already")
    if old: sys.exit(f"{repo} holds a {'draft of' if old[0]['draft'] else 'release'} {tag} already (release ID {old[0]['id']}). Delete a draft that a failed run left, then run the release again.")
    print(f"{repo} holds no release and no draft {tag}")


if __name__ == "__main__": main(sys.argv[1:])
