"""Mises à jour : interroge les « Releases » GitHub, télécharge l'installateur et le lance."""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

from version import UPDATE_REPO, __version__

UA = {"User-Agent": f"Zephyr/{__version__}", "Accept": "application/vnd.github+json"}


def parse_version(v):
    nums = re.findall(r"\d+", str(v))
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def is_newer(remote, local=__version__):
    return parse_version(remote) > parse_version(local)


def check(repo=UPDATE_REPO, timeout=6):
    """None si à jour, sinon {"version", "notes", "url", "size", "page"}."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    tag = data.get("tag_name", "")
    if not is_newer(tag):
        return None
    asset = next((a for a in data.get("assets", [])
                  if "setup" in a.get("name", "").lower() and a["name"].lower().endswith(".exe")), None)
    if not asset:
        return None
    return {"version": tag.lstrip("vV"), "notes": (data.get("body") or "").strip(),
            "url": asset["browser_download_url"], "size": asset.get("size", 0), "page": data.get("html_url")}


def download(info, progress=None, cancel=None):
    """Télécharge l'installateur dans %TEMP% et renvoie son chemin."""
    path = os.path.join(tempfile.gettempdir(), f"Zephyr-Setup-{info['version']}.exe")
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=30) as r, open(path + ".part", "wb") as f:
        total = int(r.headers.get("Content-Length") or info.get("size") or 0)
        done = 0
        while True:
            if cancel and cancel():
                raise InterruptedError("téléchargement annulé")
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    os.replace(path + ".part", path)
    return path


def install(path):
    """Lance l'installateur en mode silencieux ; il ferme Zéphyr, met à jour puis le relance."""
    if sys.platform != "win32":
        raise RuntimeError("Mise à jour automatique disponible uniquement sous Windows")
    subprocess.Popen([path, "/SILENT", "/SP-", "/NOCANCEL", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                     close_fds=True, creationflags=0x00000008)  # DETACHED_PROCESS
