"""Source resolution.

Given a user-supplied source identifier (owner/repo, full URL, local path),
produce a Path to a local directory containing the plugin source. The caller
is responsible for cleaning up the temporary dir if applicable.

Resolution priority:
1. local path (absolute or starts with ``.``)  → copy into a temp dir
2. ``owner/repo[@ref]``                        → github clone (depth 1)
3. ``https://...``                              → generic git clone
4. ``git@host:owner/repo.git``                 → generic git clone

Fallback when ``git`` is missing: GitHub tarball API via ``urllib.request``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

_GITHUB_SHORTHAND = re.compile(r"^[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+(@.+)?$")


@dataclass
class Resolved:
    path: Path
    """Local directory containing the plugin source."""
    source: str
    """The canonical source identifier (e.g. ``owner/repo``)."""
    ref: Optional[str]
    """Resolved ref (commit SHA when possible, else tag/branch)."""
    is_local: bool
    """Whether the source was a local path (no cleanup of temp dir on local)."""
    cleanup: Optional[Path] = None
    """If set, caller should rmtree this path when done."""


def resolve(spec: str, *, token: Optional[str] = None) -> Resolved:
    """Resolve a source spec into a local directory.

    Raises ``ValueError`` for invalid specs; ``RuntimeError`` for fetch errors.
    """
    # Local path
    if spec.startswith(("/", "./", "../", "~")):
        p = Path(os.path.expanduser(spec)).resolve()
        if not p.exists():
            raise ValueError(f"local path does not exist: {p}")
        if not p.is_dir():
            raise ValueError(f"local path is not a directory: {p}")
        return Resolved(path=p, source=str(p), ref=None, is_local=True, cleanup=None)

    # owner/repo[@ref] shorthand
    if _GITHUB_SHORTHAND.match(spec) and "://" not in spec and not spec.startswith("git@"):
        repo, ref = _split_ref(spec)
        url = f"https://github.com/{repo}.git"
        return _clone_or_tarball(url=url, ref=ref, source=repo, token=token)

    # Full URL
    if spec.startswith(("http://", "https://", "git@", "ssh://")):
        url, ref = _split_url_ref(spec)
        return _clone_or_tarball(url=url, ref=ref, source=url.removesuffix(".git"), token=token)

    raise ValueError(f"unrecognized source: {spec!r}")


def _split_ref(spec: str) -> Tuple[str, Optional[str]]:
    if "@" in spec:
        repo, _, ref = spec.partition("@")
        return repo, ref or None
    return spec, None


def _split_url_ref(spec: str) -> Tuple[str, Optional[str]]:
    # Allow `https://github.com/foo/bar@v1.2.3` shorthand
    if "@" in spec.split("/")[-1] and not spec.startswith("git@"):
        url, _, ref = spec.rpartition("@")
        if "://" in url:
            return url, ref or None
    return spec, None


def _have_git() -> bool:
    return shutil.which("git") is not None


def _clone_or_tarball(
    *,
    url: str,
    ref: Optional[str],
    source: str,
    token: Optional[str],
) -> Resolved:
    tmp = Path(tempfile.mkdtemp(prefix="cursor-installer-"))
    try:
        if _have_git():
            sha = _git_clone(url=url, ref=ref, dest=tmp, token=token)
            return Resolved(path=tmp, source=source, ref=sha or ref, is_local=False, cleanup=tmp)
        # Fallback: tarball API (GitHub only)
        if "github.com" in url:
            sha_or_ref = _github_tarball(url=url, ref=ref, dest=tmp, token=token)
            return Resolved(path=tmp, source=source, ref=sha_or_ref, is_local=False, cleanup=tmp)
        raise RuntimeError(
            f"git not on PATH and {url} is not a GitHub URL; install git and retry"
        )
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _git_clone(*, url: str, ref: Optional[str], dest: Path, token: Optional[str]) -> Optional[str]:
    env = os.environ.copy()
    if token:
        # Use askpass workaround: embed token in URL only for github.com URLs.
        if url.startswith("https://github.com/"):
            url = url.replace("https://", f"https://x-access-token:{token}@", 1)
    args = ["git", "clone", "--depth", "1"]
    if ref:
        args += ["--branch", ref]
    args += [url, str(dest)]
    try:
        subprocess.run(args, check=True, capture_output=True, env=env, text=True)
    except subprocess.CalledProcessError as e:
        # Branch/tag-only `--branch` flag is incompatible with arbitrary commit SHAs.
        # Fall back to a full clone + checkout for that case.
        if ref and "Remote branch" in (e.stderr or ""):
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            subprocess.run(
                ["git", "clone", url, str(dest)],
                check=True, capture_output=True, env=env, text=True,
            )
            subprocess.run(
                ["git", "checkout", "--quiet", ref],
                check=True, capture_output=True, cwd=str(dest), env=env, text=True,
            )
        else:
            raise RuntimeError(
                f"git clone failed for {url}: {e.stderr.strip() if e.stderr else e}"
            ) from e
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(dest), check=True, capture_output=True, text=True
        ).stdout.strip()
        return sha[:7]
    except subprocess.CalledProcessError:
        return None


_GH_URL_RE = re.compile(r"^https://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$")


def _github_tarball(*, url: str, ref: Optional[str], dest: Path, token: Optional[str]) -> Optional[str]:
    m = _GH_URL_RE.match(url)
    if not m:
        raise RuntimeError(f"cannot parse GitHub URL: {url}")
    owner, repo = m.group(1), m.group(2)
    use_ref = ref or "HEAD"
    api = f"https://api.github.com/repos/{owner}/{repo}/tarball/{use_ref}"
    req = urllib.request.Request(api, headers={"User-Agent": "cursor-installer"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            f"GitHub tarball fetch failed ({e.code}): {e.reason} — "
            f"try setting GH_TOKEN or --token if the repo is private"
        ) from e

    tar_path = dest / "_source.tar.gz"
    tar_path.write_bytes(data)
    with tarfile.open(tar_path) as tf:
        members = tf.getmembers()
        # GitHub wraps the tree in a top-level dir; flatten it.
        if not members:
            raise RuntimeError("empty tarball")
        top = members[0].name.split("/", 1)[0] + "/"
        for m_ in members:
            if not m_.name.startswith(top):
                continue
            m_.name = m_.name[len(top):]
            if not m_.name:
                continue
            tf.extract(m_, dest, set_attrs=False)
    tar_path.unlink(missing_ok=True)
    return use_ref
