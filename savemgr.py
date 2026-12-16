"""Read-only save archive integration with the documented Garlic SaveMgr API."""
import hashlib
import ipaddress
import os
import re
import secrets
import urllib.request
import urllib.parse
import zipfile
from pathlib import Path

MAX_ARCHIVE = 512 * 1024 * 1024

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def package_url(ip, title):
    address = ipaddress.IPv4Address(ip)
    if not any(address in ipaddress.IPv4Network(n) for n in (
        "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"
    )):
        raise ValueError("Use a private LAN IPv4 address.")
    title = title.strip().upper()
    if not re.fullmatch(r"(PPSA|CUSA)[0-9]{5}", title):
        raise ValueError("Enter a valid PPSA or CUSA title ID.")
    return f"http://{address}:8082/api/cloud/package_title?" + urllib.parse.urlencode({"id": title})

def download_title_archive(ip, title, directory, *, opener=None, progress=None):
    """Save the complete title archive (possibly multiple local users), never install it."""
    url = package_url(ip, title)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    name = f"savemgr-{title.strip().upper()}-{secrets.token_hex(12)}.zip"
    final = directory / name
    tmp = directory / (name + ".part")
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    digest = hashlib.sha256()
    received = 0
    try:
        with opener.open(url, timeout=30) as response, tmp.open("xb") as output:
            length = response.headers.get("Content-Length")
            expected = int(length) if length is not None else None
            if expected is not None and not 0 < expected <= MAX_ARCHIVE:
                raise ValueError("Archive size is outside the supported range.")
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_ARCHIVE:
                    raise ValueError("Archive exceeds 512 MiB.")
                output.write(chunk)
                digest.update(chunk)
                if progress:
                    progress(received, expected)
            if not received or (expected is not None and expected != received):
                raise ValueError("Archive is empty or incomplete.")
            output.flush()
            os.fsync(output.fileno())
        with zipfile.ZipFile(tmp) as archive:
            entries = archive.infolist()
            if not entries or not any(not x.is_dir() for x in entries):
                raise ValueError("SaveMgr returned an empty archive.")
            if sum(x.file_size for x in entries) > 2 * MAX_ARCHIVE:
                raise ValueError("Archive exceeds the verification size limit.")
            if archive.testzip() is not None:
                raise ValueError("Archive failed ZIP integrity verification.")
        tmp.rename(final)
        return name, digest.hexdigest(), received
    finally:
        tmp.unlink(missing_ok=True)


def list_inventory(ip, *, opener=None):
    """Read actual on-console PS5 save/user inventory. Excludes USB and PS4 entries."""
    import json
    # Reuse the same LAN-only validation as archive downloads.
    base = package_url(ip, "PPSA00000").split("/api/", 1)[0]
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def get(path, key):
        with opener.open(base + path, timeout=8) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("SaveMgr inventory is too large.")
        obj = json.loads(raw)
        if not isinstance(obj, dict) or not isinstance(obj.get(key), list):
            raise ValueError("Unexpected SaveMgr inventory response.")
        return obj[key]
    users = {}
    for user in get("/api/users", "users"):
        if isinstance(user, dict) and isinstance(user.get("id"), str) and user["id"]:
            users[user["id"]] = str(user.get("name") or user["id"])
    groups = {}
    for save in get("/api/saves", "saves"):
        if not isinstance(save, dict) or save.get("type") != "ps5" or save.get("usb"):
            continue
        uid, title = save.get("uid"), save.get("title_id")
        if not isinstance(uid, str) or not uid or not isinstance(title, str) or not re.fullmatch(r"PPSA[0-9]{5}", title):
            continue
        key = (uid, title)
        if key not in groups:
            groups[key] = {"uid": uid, "user": users.get(uid, uid), "title": title,
                           "game": str(save.get("title_name") or title), "count": 0}
        groups[key]["count"] += 1
    return sorted(groups.values(), key=lambda row: (row["user"].casefold(), row["game"].casefold(), row["title"]))
