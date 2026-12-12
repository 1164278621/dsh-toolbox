# -*- coding: utf-8 -*-
r"""dl_multi.py -- 按 IDM 的思路做多线程分段下载：把文件切成块，多连接并行抓，断点续传。

用法：
  python tools\dl_multi.py <url> <outdir> [name] [--connections 8] [--block 8M]

特点：
  * HEAD 先探测大小与是否支持 Range；不支持就退回单线程
  * 每个块一个 Range 请求，多线程并行，各自 seek 写入预分配文件
  * 状态文件 <name>.dlstate.json 记录已完成块，断了能续
  * 结束时校验大小
"""
import json
import os
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"


def _open(url, headers=None, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)


def probe(url):
    last = None
    for i in range(4):
        try:
            with _open(url) as r:
                size = int(r.headers.get("Content-Length") or 0)
                ranges = (r.headers.get("Accept-Ranges") or "").lower() == "bytes"
                return size, ranges, r.geturl()
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last


def download(url, outdir, name=None, connections=8, block_mb=8):
    os.makedirs(outdir, exist_ok=True)
    name = name or os.path.basename(url.split("?")[0])
    dest = os.path.join(outdir, name)
    state_path = dest + ".dlstate.json"
    size, ranges, final_url = probe(url)
    print(f"[multi] final url host: {final_url.split('/')[2]}", flush=True)
    if not size:
        print("[multi] 无法获取大小，退回单线程")
        return 1
    if not ranges:
        print("[multi] 服务器不支持 Range，退回单线程")
        return 1
    block = block_mb * 1024 * 1024
    blocks = [(i, min((i + 1) * block, size) - 1) for i in range((size + block - 1) // block)]
    done = set()
    if os.path.exists(state_path):
        try:
            st = json.load(open(state_path, encoding="utf-8"))
            if st.get("size") == size:
                done = set(st.get("done", []))
        except Exception:
            done = set()
    remaining = [b for b in blocks if b[0] not in done]
    print(f"[multi] {size/1048576:.1f} MB, {len(blocks)} blocks, 已有 {len(done)}, 待下 {len(remaining)}", flush=True)
    if not remaining:
        return 0
    # 预分配
    with open(dest, "r+b" if os.path.exists(dest) else "wb") as f:
        f.truncate(size)
    lock = threading.Lock()
    got = [sum(1 for _ in done) * block]
    start_t = time.time()
    last_print = [start_t]

    def fetch(item):
        idx, end = item
        start = idx * block
        for attempt in range(1, 5):
            try:
                with _open(final_url, {"Range": f"bytes={start}-{end}"}) as r:
                    data = r.read()
                if len(data) != end - start + 1:
                    raise IOError(f"block {idx} short: {len(data)}")
                with open(dest, "r+b") as f:
                    f.seek(start)
                    f.write(data)
                with lock:
                    done.add(idx)
                    got[0] += len(data)
                    if time.time() - last_print[0] > 5:
                        last_print[0] = time.time()
                        rate = got[0] / 1048576 / max(0.1, time.time() - start_t)
                        print(f"[multi] {got[0]/1048576:7.1f}/{size/1048576:.1f} MB  {rate:5.1f} MB/s", flush=True)
                    if len(done) % 8 == 0:
                        json.dump({"size": size, "done": sorted(done)}, open(state_path, "w", encoding="utf-8"))
                return True
            except Exception as e:
                if attempt == 4:
                    print(f"[multi] block {idx} failed: {e}", flush=True)
                    return False
                time.sleep(1.5 * attempt)

    ok = 0
    with ThreadPoolExecutor(max_workers=connections) as ex:
        futs = [ex.submit(fetch, b) for b in remaining]
        for fu in as_completed(futs):
            if fu.result():
                ok += 1
    json.dump({"size": size, "done": sorted(done)}, open(state_path, "w", encoding="utf-8"))
    if len(done) == len(blocks) and os.path.getsize(dest) == size:
        os.remove(state_path)
        print(f"[multi] 完成 {dest}  {size/1048576:.1f} MB  {size/1048576/max(0.1,time.time()-start_t):.1f} MB/s", flush=True)
        return 0
    print(f"[multi] 未完成：{len(done)}/{len(blocks)} blocks", flush=True)
    return 2


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    conns, block = 8, 8
    for a in sys.argv[1:]:
        if a.startswith("--connections"):
            conns = int(a.split("=", 1)[1])
        if a.startswith("--block"):
            v = a.split("=", 1)[1].lower().replace("m", "")
            block = int(v)
    if len(args) < 2:
        print(__doc__)
        return 1
    url, outdir = args[0], args[1]
    name = args[2] if len(args) > 2 else None
    return download(url, outdir, name, conns, block)


if __name__ == "__main__":
    sys.exit(main())
