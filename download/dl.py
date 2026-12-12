#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""dl.py -- the downloader that actually works in this sandbox.

Facts learned the hard way (2026-10-30, again 2026-12-11):
  * curl / Invoke-WebRequest / aria2c all die on TLS here
    (schannel SEC_E_NO_CREDENTIALS / "Failed to initialize WinTLS context handle")
  * Python's OpenSSL stack goes through fine
  * IDM only obeys /d when it is already running; the sandbox cannot start it

So: python is the reliable engine, IDM stays the "when it's already open" fast path.

usage:
  tools\py.cmd tools\dl.py <url> [outdir] [name] [--retries 3]

Prints one progress line per ~8 MB and a final JSON line.
Exit: 0 ok, 1 failed, 2 size mismatch.
"""
import json
import os
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

GH_MIRROR = "https://gh-proxy.com/"


def use_mirror(url):
    """把 GitHub 直链改写成镜像链；非 GitHub 原样返回。"""
    for host in ("https://github.com/", "https://raw.githubusercontent.com/",
                 "https://objects.githubusercontent.com/", "https://codeload.github.com/",
                 "https://gist.githubusercontent.com/"):
        if url.startswith(host):
            return GH_MIRROR + url
    return url


_OPENER = None


def _urlopen(req, timeout=30):
    if _OPENER is not None:
        return _OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def guess_name(url):
    path = url.split("?")[0]
    name = path.rstrip("/").split("/")[-1]
    return urllib.request.unquote(name) or "download.bin"


def probe(url, seconds=4.0, max_bytes=8 * 1024 * 1024):
    """Measure what this link actually gives us, then we can estimate the whole file."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Range": f"bytes=0-{max_bytes - 1}"})
    t0 = time.time()
    got = 0
    try:
        with _urlopen(req, timeout=20) as r:
            cr = r.headers.get("Content-Range") or ""
            total = 0
            if "/" in cr:
                try:
                    total = int(cr.split("/")[-1])
                except ValueError:
                    total = 0
            while time.time() - t0 < seconds and got < max_bytes:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                got += len(chunk)
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    dt = max(0.05, time.time() - t0)
    mbps = got / 1048576 / dt
    est = (total / 1048576 / mbps) if (total and mbps > 0) else None
    return {"ok": True, "mbps": round(mbps, 2), "sampled_mb": round(got / 1048576, 2),
            "size_mb": round(total / 1048576, 1) if total else None,
            "est_seconds_python": round(est, 0) if est else None}


def download(url, outdir, name, retries=2):
    os.makedirs(outdir, exist_ok=True)
    dest = os.path.join(outdir, name)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print(json.dumps({"ok": True, "engine": "skip", "path": dest,
                          "bytes": os.path.getsize(dest)}, ensure_ascii=False))
        return 0

    for attempt in range(1, retries + 1):
        try:
            tmp = dest + ".part"
            offset = os.path.getsize(tmp) if os.path.exists(tmp) else 0
            headers = {"User-Agent": UA}
            if offset:
                headers["Range"] = f"bytes={offset}-"
            req = urllib.request.Request(url, headers=headers)
            t0 = time.time()
            with _urlopen(req, timeout=30) as r:
                if offset and r.status != 206:
                    offset = 0
                total = int(r.headers.get("Content-Length") or 0) + offset
                print(f"[dl] attempt {attempt} http {r.status} total {total/1048576:.1f} MB"
                      + (f" resume {offset/1048576:.1f} MB" if offset else ""), flush=True)
                got = offset
                last = offset
                with open(tmp, "ab" if offset else "wb") as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        if got - last >= 8 * 1024 * 1024:
                            last = got
                            rate = (got - offset) / 1048576 / max(0.1, time.time() - t0)
                            print(f"[dl] {got/1048576:6.1f} MB  {rate:5.1f} MB/s", flush=True)
                os.replace(tmp, dest)
            size = os.path.getsize(dest)
            if total and size != total:
                print(f"[dl] size mismatch: got {size}, expected {total}", flush=True)
                os.remove(dest)
                continue
            print(json.dumps({"ok": True, "engine": "python", "path": dest, "bytes": size,
                              "seconds": round(time.time() - t0, 1)}, ensure_ascii=False))
            return 0
        except Exception as e:
            print(f"[dl] attempt {attempt} failed: {type(e).__name__}: {e}", flush=True)
            if attempt < retries:
                time.sleep(3 * attempt)
    print(json.dumps({"ok": False, "url": url}, ensure_ascii=False))
    return 1


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    retries = 2
    for a in sys.argv[1:]:
        if a.startswith("--retries"):
            retries = int(a.split("=")[1]) if "=" in a else 3
    global _OPENER
    url = args[0]
    if "--gh" in sys.argv:
        url = use_mirror(url)
        _OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        print(f"[dl] mirror: {url[:80]}", flush=True)
    if "--probe" in sys.argv:
        print(json.dumps(probe(url), ensure_ascii=False))
        return 0
    outdir = args[1] if len(args) > 1 else (r"F:\下载" if os.path.isdir(r"F:\下载") else os.getcwd())
    name = args[2] if len(args) > 2 else guess_name(url)
    return download(url, outdir, name, retries)


if __name__ == "__main__":
    sys.exit(main())
