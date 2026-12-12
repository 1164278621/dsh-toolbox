# -*- coding: utf-8 -*-
r"""dl_fast.py -- 按 IDM 思路重写：连接复用 + 小段动态调度 + 失败重试。

用法：
  python tools\dl_fast.py <url> <outdir> [name] [--connections 8]

要点（看 IDM 官方说明和 pget/pdman 后总结）：
  1. 先解析最终地址，所有连接打同一个 host，复用 TLS（keep-alive），不反复握手；
  2. 文件切成 1MB 小段，谁空谁拿下一段，天然动态平衡，不出现"大段拖尾"；
  3. 每段独立重试（指数退避），失败的段重新入队；
  4. 预分配文件，各线程 seek 写入，最后校验大小。
"""
import http.client
import os
import sys
import threading
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
SEG = 1024 * 1024


def resolve(url):
    last = None
    for i in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                size = int(r.headers.get("Content-Length") or 0)
                return size, r.geturl()
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    conns = 8
    for a in sys.argv[1:]:
        if a.startswith("--connections"):
            conns = int(a.split("=", 1)[1])
    if len(args) < 2:
        print(__doc__)
        return 1
    url, outdir = args[0], args[1]
    name = args[2] if len(args) > 2 else os.path.basename(url.split("?")[0])
    os.makedirs(outdir, exist_ok=True)
    dest = os.path.join(outdir, name)
    size, final = resolve(url)
    print(f"[fast] {size/1048576:.1f} MB, host={final.split('/')[2]}", flush=True)
    u = urllib.parse.urlsplit(final)
    path = u.path + ("?" + u.query if u.query else "")
    host = u.hostname
    port = u.port or 443
    nseg = (size + SEG - 1) // SEG
    pending = list(range(nseg))  # 段号
    lock = threading.Lock()
    done = [0]
    start_t = time.time()
    last = [start_t]
    stop = threading.Event()

    with open(dest, "wb") as f:
        f.truncate(size)

    def worker():
        conn = None
        while not stop.is_set():
            with lock:
                if not pending:
                    return
                idx = pending.pop()
            start = idx * SEG
            end = min(start + SEG, size) - 1
            ok = False
            for attempt in range(1, 5):
                try:
                    if conn is None:
                        conn = http.client.HTTPSConnection(host, port, timeout=120)
                    conn.request("GET", path, headers={
                        "User-Agent": UA, "Range": f"bytes={start}-{end}",
                        "Accept-Encoding": "identity", "Connection": "keep-alive"})
                    resp = conn.getresponse()
                    data = resp.read()
                    if resp.status not in (200, 206) or len(data) != end - start + 1:
                        raise IOError(f"status {resp.status} len {len(data)}")
                    with open(dest, "r+b") as f:
                        f.seek(start)
                        f.write(data)
                    ok = True
                    break
                except Exception:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None
                    time.sleep(0.5 * attempt)
            if not ok:
                with lock:
                    pending.append(idx)  # 放回去，最后再试
                if attempt >= 4:
                    time.sleep(1)
                continue
            with lock:
                done[0] += end - start + 1
                if time.time() - last[0] > 3:
                    last[0] = time.time()
                    rate = done[0] / 1048576 / max(0.1, time.time() - start_t)
                    print(f"[fast] {done[0]/1048576:7.1f}/{size/1048576:.1f} MB  {rate:5.1f} MB/s", flush=True)
        try:
            conn.close()
        except Exception:
            pass

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(conns)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok = done[0] == size and os.path.getsize(dest) == size
    elapsed = time.time() - start_t
    print(f"[fast] {'完成' if ok else '未完成'} {size/1048576:.1f} MB  {elapsed:.1f}s  "
          f"{size/1048576/max(0.1,elapsed):.2f} MB/s", flush=True)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
