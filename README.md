# dsh-toolbox

一组自用的小工具：**下载器** + **聊天记录阅读流水线**。纯 Python 标准库，无第三方依赖，Windows / Linux / macOS 通用。

## download/

| 文件 | 思路 | 适用 |
|---|---|---|
| `dl.py` | 单连接 + 断点续传（`.part`） | 默认；受限网络、镜像站最稳 |
| `dl_fast.py` | 多连接小段 + keep-alive 复用 TLS（实验） | 服务器不掐连接时更快 |
| `dl_multi.py` | 静态分块多线程 + 状态文件（实验） | 对照用 |

用法：

```bash
python download/dl.py <url> <outdir> [name] [--retries 3]
python download/dl_fast.py <url> <outdir> [name] [--connections 8]
python download/dl_multi.py <url> <outdir> [name] [--connections 8] [--block 8M]
```

说明：多连接不一定更快。实测 hf-mirror 对单连接约 8~9 MB/s，对多连接会限速甚至重置（`WinError 10054`）。
若追求满速，商业下载器（IDM 等）的动态分段 + 连接复用更成熟；本仓库的多连接脚本是实验性质，默认请用 `dl.py`。

## 后续

`chat-reader/`（聊天记录整合、画像、关键窗口、本地模型摘要）在整理中，脚本需要先脱敏（去掉本机路径与个人数据）再上传。

## 许可

MIT
