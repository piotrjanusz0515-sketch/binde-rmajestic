# -*- coding: utf-8 -*-
"""Aktualizacje bindera przez GitHub Releases."""

import io
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

# >>> USTAW SWOJE REPOZYTORIUM (publiczne), np. "janek/binder" <<<
GITHUB_REPO = "piotrjanusz0515-sketch/majestic-binder"

BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backup_update"
MAIN_FILE = "binder_radial.py"
ALLOWED_SUFFIXES = (".py", ".ico")   # binds.json, hasła i klucze nigdy nie są ruszane


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": "MajesticBinder-Updater",
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError("Nie znaleziono wydania. Sprawdź nazwę repozytorium i czy jest publiczne.")
        if e.code in (403, 429):
            raise RuntimeError("GitHub ograniczył liczbę zapytań. Spróbuj za godzinę.")
        raise RuntimeError(f"Błąd GitHub: HTTP {e.code}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Brak połączenia z GitHubem ({e.reason}).")


def _version(text: str) -> tuple:
    """'v3.10' -> (3, 10, 0, 0)"""
    nums = [int(x) for x in re.findall(r"\d+", text or "")][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def _latest() -> dict:
    if GITHUB_REPO.startswith("TWOJ_"):
        raise RuntimeError("Ustaw GITHUB_REPO w pliku updater.py.")
    return json.loads(_get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"))


def check(current: str) -> dict:
    try:
        rel = _latest()
        tag = rel.get("tag_name", "")
        return {
            "ok": True,
            "current": current,
            "latest": tag,
            "newer": _version(tag) > _version(current),
            "notes": rel.get("body") or "",
        }
    except Exception as e:
        return {"ok": False, "current": current, "error": str(e)}


def _replace(path: Path, data: bytes):
    tmp = path.with_name(path.name + ".new")
    tmp.write_bytes(data)
    for attempt in range(5):   # OneDrive / antywirus potrafią chwilowo blokować plik
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.1 * (attempt + 1))
    tmp.unlink(missing_ok=True)
    raise RuntimeError(f"Plik {path.name} jest zablokowany.")


def install(current: str) -> str:
    """Pobiera i instaluje najnowsze wydanie. Zwraca jego tag."""
    rel = _latest()
    tag = rel.get("tag_name", "")
    if _version(tag) <= _version(current):
        raise RuntimeError("Masz już najnowszą wersję.")

    files = {}
    with zipfile.ZipFile(io.BytesIO(_get(rel["zipball_url"]))) as z:
        for name in z.namelist():
            parts = name.split("/")
            # tylko pliki z głównego katalogu repo (pierwszy człon to folder z archiwum)
            if len(parts) == 2 and "\\" not in parts[1] and ":" not in parts[1] \
                    and parts[1].lower().endswith(ALLOWED_SUFFIXES):
                files[parts[1]] = z.read(name)

    if MAIN_FILE not in files:
        raise RuntimeError(f"W wydaniu {tag} brakuje pliku {MAIN_FILE}.")

    # najpierw sprawdzamy wszystko, dopiero potem cokolwiek podmieniamy
    for name, data in files.items():
        if name.endswith(".py"):
            try:
                compile(data, name, "exec")
            except (SyntaxError, ValueError) as e:
                raise RuntimeError(f"Błąd składni w {name}: {e}. Nic nie zmieniono.")

    m = re.search(rb'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', files[MAIN_FILE], re.M)
    if not m or _version(m.group(1).decode()) != _version(tag):
        raise RuntimeError(f"APP_VERSION w {MAIN_FILE} nie zgadza się z tagiem {tag}. Nic nie zmieniono.")

    BACKUP_DIR.mkdir(exist_ok=True)
    existed = [n for n in files if (BASE_DIR / n).exists()]
    for name in existed:
        shutil.copy2(BASE_DIR / name, BACKUP_DIR / name)

    done = []
    try:
        for name, data in files.items():
            _replace(BASE_DIR / name, data)
            done.append(name)
    except Exception:
        for name in done:
            if name in existed:
                shutil.copy2(BACKUP_DIR / name, BASE_DIR / name)
            else:
                (BASE_DIR / name).unlink(missing_ok=True)
        raise
    return tag
