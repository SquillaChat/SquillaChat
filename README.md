# SquillaChat

基于 [TokenRhythm/squillachat](https://github.com/TokenRhythm/squillachat)（Apache-2.0）深度裁切重构的轻量级 **Docker + WebUI** 单机应用。

## 核心能力

1. **多模态对话工作台** — 会话级上下文严格隔离（无长期记忆、无 Agent 工具调用）。支持 OpenAI Compatible 与 Anthropic Compatible 双协议流式对话，兼容 `reasoning_content`（推理模型）与 Anthropic `thinking` 块；图片直传（PNG/JPEG/WebP/GIF）、文档本地解析注入（PDF/DOCX/XLSX/PPTX/TXT/MD/CSV/代码文件），消息级复制 / 编辑重发 / 删除 / 清空，展示 TTFT、总耗时与 usage Token 统计。
2. **零费用 API 可用性测试台** — 严格**仅调用 `GET /models`** 探针，绝不产生 Token 计费。手动批量检活（全量 / 勾选 / 失败重试，可配并发数与超时）+ APScheduler 定时自动轮询（渠道级间隔 5m/15m/30m/1h，容器重启自动恢复）。状态分类：`UP` / `AUTH_ERROR` / `NOT_FOUND` / `RATE_LIMITED` / `SERVER_ERROR` / `TIMEOUT` / `NETWORK_ERROR`；采集 HTTP 状态码、RTT、模型总数与关注模型命中率；24h/7d 可用率与延迟趋势看板，异常点可展开原始响应；历史保留天数可配置（默认 30 天自动清理）。
3. **生图工作台**（OpenAI Compatible）— 文生图 `POST /images/generations` 与图生图/编辑 `POST /images/edits`（multipart，支持蒙版），空可选参数不透传；产物统一落盘 `/var/lib/squillachat/media/images/`，SQLite 仅存元数据；支持大图预览、原图下载、结果一键转图生图。

## 部署

直接使用 `docker run`（无需任何环境变量文件）：

```bash
docker run -d --name squillachat --restart unless-stopped \
  -p 18791:18791 \
  -e SQUILLACHAT_AUTH_PASSWORD=你的登录密码 \
  -v /your/host/data:/var/lib/squillachat \
  -v /your/host/config:/etc/squillachat \
  ghcr.io/squillachat/squillachat:latest

# WebUI: http://<宿主机IP>:18791
```

- 端口默认映射宿主机**全部网卡**（`-p 18791:18791`），局域网内设备可直接访问；如需仅本机访问可改用 `-p 127.0.0.1:18791:18791`。
- 目录映射：`/var/lib/squillachat`（数据库、生图产物、密钥）、`/etc/squillachat`（本地配置）。
- 单容器、非 root 运行；仅供个人 Docker 部署使用，**不对外提供 API 服务**。
- 鉴权：OAuth2 风格 JWT Bearer。登录密码由 `SQUILLACHAT_AUTH_PASSWORD` 环境变量提供（留空则关闭鉴权）；登录后签发 30 天有效 JWT，前端 localStorage 存储并以 `Authorization: Bearer` 调用受保护接口。
- 也可使用 `docker compose up -d`（compose.yaml 仅供参考）。

## 协议支持

| 协议 | 鉴权 | 端点 |
| --- | --- | --- |
| OpenAI Compatible | `Authorization: Bearer <key>` | `GET /models` · `POST /chat/completions` · `POST /images/generations` · `POST /images/edits` |
| Anthropic Compatible | `x-api-key` + `anthropic-version`（渠道级可覆盖，默认 `2023-06-01`） | `GET /models` · `POST /messages` |

Base URL 自动规范化尾部斜杠；非 2xx 响应完整透传状态码与原始响应体。API Key 落盘加密存储（Fernet，密钥文件位于数据目录）。

## 数据模型

5 张核心表：`channels`、`health_checks`（含 `(channel_id, checked_at)` 联合索引）、`chat_sessions`、`chat_messages`（外键级联删除）、`image_tasks`。

## 本地开发

```bash
uv venv && uv pip install -e .          # 后端 (Python 3.12+)
SQUILLACHAT_DATA_DIR=./data SQUILLACHAT_AUTH_MODE=none python -m squillachat.gateway
cd squillachat-webui && npm install && npm run dev   # 前端 (Vite dev proxy → :18791)
npm run build                           # 产物输出 src/squillachat/gateway/static/dist/
```

## License

Apache-2.0（沿用上游 LICENSE）。

## 本地验证规范

本地开发/验证过程中启动的容器（测试容器、mock 上游等）在验证结束后必须立即删除，不得保留：

```bash
docker rm -f squillachat-test
```
