"""
Data sync utilities for OEIS exports.

Responsibilities:
- Download stripped/names (and optional keywords) files to configured paths.
- Optionally clone the oeisdata mirror for richer metadata (keywords).

Notes:
- Uses stdlib only to keep the tool easy to install anywhere.
- Download is skipped when the destination file already exists unless `force=True`.
- Supports local file paths/URIs as sources to stay usable in sandboxed or offline environments.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import urllib.request
from http.client import HTTPException
from pathlib import Path
from typing import Dict, Optional, Union
from urllib.parse import urlparse

from . import USER_AGENT
from .file_io import publication_lock, staged_path

DEFAULT_STRIPPED_URL = "https://oeis.org/stripped.gz"
DEFAULT_NAMES_URL = "https://oeis.org/names.gz"
DEFAULT_OEISDATA_REPO = "https://github.com/oeis/oeisdata"
HTTP_TIMEOUT_S = 30
CLONE_TIMEOUT_S = 600


def _coerce_local_path(url: Union[str, Path]) -> Optional[Path]:
    """
    Return a Path if the URL points to a local file (path or file:// URI),
    otherwise None.
    """
    if isinstance(url, Path):
        return url

    parsed = urlparse(str(url))
    if not parsed.scheme:
        return Path(url)
    if parsed.scheme == "file":
        path = urllib.request.url2pathname(parsed.path)
        # Preserve the existing local root prefix convention for non-localhost URIs.
        return Path(f"/{parsed.netloc}{path}" if parsed.netloc not in ("", "localhost") else path)

    candidate_path = Path(str(url))
    return candidate_path if candidate_path.exists() else None


def download_file(url: Union[str, Path], dest: Path, *, force: bool = False, chunk_size: int = 64 * 1024) -> Dict:
    """
    Stream a file (local or remote) to `dest`, creating parent dirs. Returns a small status dict.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists() and not force:
        return {"path": dest, "status": "skipped", "bytes": dest.stat().st_size}

    local_src = _coerce_local_path(url)
    try:
        with staged_path(dest) as tmp:
            if local_src is not None:
                with local_src.open("rb") as inp, tmp.open("wb") as out:
                    shutil.copyfileobj(inp, out, length=chunk_size)
            else:
                request = urllib.request.Request(str(url), headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as resp, tmp.open("wb") as out:
                    shutil.copyfileobj(resp, out, length=chunk_size)
            size = tmp.stat().st_size
            if force:
                tmp.replace(dest)
            else:
                try:
                    os.link(tmp, dest)  # Publish only if another writer did not beat us to it.
                except FileExistsError:
                    return {"path": dest, "status": "skipped", "bytes": dest.stat().st_size}
    except (OSError, ValueError, HTTPException) as exc:
        raise RuntimeError(f"Failed to download {url}: {exc}") from exc

    return {"path": dest, "status": "downloaded", "bytes": size}


def clone_oeisdata_repo(dest: Path, *, repo_url: str = DEFAULT_OEISDATA_REPO, force: bool = False) -> Dict:
    """
    Clone the oeisdata mirror (or alternate repo_url) into `dest`.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    recovery = dest.with_name(f".{dest.name}.clone-tmp")
    backup = recovery / "previous"

    def recover() -> None:
        if (backup.exists() or backup.is_symlink()) and not (dest.exists() or dest.is_symlink()):
            backup.replace(dest)
        if recovery.exists():
            shutil.rmtree(recovery)

    with publication_lock(dest):
        recover()
        if (dest.exists() or dest.is_symlink()) and not force:
            return {"path": dest, "status": "skipped"}

    with tempfile.TemporaryDirectory(prefix=f".{dest.name}.clone-", dir=dest.parent) as work:
        clone = Path(work) / "repo"
        result = subprocess.run(
            ["git", "clone", "--depth", "1", "--", repo_url, str(clone)],
            text=True,
            capture_output=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL,
            timeout=CLONE_TIMEOUT_S,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"git clone failed: {result.stderr.strip()}")

        with publication_lock(dest):
            recover()
            if dest.exists() or dest.is_symlink():
                if not force:  # Destination appeared while the clone was running.
                    return {"path": dest, "status": "skipped"}
                recovery.mkdir()
                dest.replace(backup)
            try:
                clone.replace(dest)
            finally:
                recover()

    return {"path": dest, "status": "cloned"}


def sync_data(
    *,
    stripped_url: Optional[str] = DEFAULT_STRIPPED_URL,
    names_url: Optional[str] = DEFAULT_NAMES_URL,
    keywords_url: Optional[str] = None,
    stripped_path: Path,
    names_path: Path,
    keywords_path: Optional[Path] = None,
    force: bool = False,
    clone_oeisdata: bool = False,
    oeisdata_path: Optional[Path] = None,
    oeisdata_url: str = DEFAULT_OEISDATA_REPO,
) -> Dict[str, Dict]:
    """
    Download OEIS exports and optionally clone oeisdata. Returns a dict of per-task statuses.
    """
    stats: Dict[str, Dict] = {}

    if stripped_url:
        stats["stripped"] = download_file(stripped_url, stripped_path, force=force)
    if names_url:
        stats["names"] = download_file(names_url, names_path, force=force)
    if keywords_url and keywords_path:
        stats["keywords"] = download_file(keywords_url, keywords_path, force=force)
    if clone_oeisdata:
        target = oeisdata_path or Path("data/raw/oeisdata")
        stats["oeisdata"] = clone_oeisdata_repo(target, repo_url=oeisdata_url, force=force)

    return stats
