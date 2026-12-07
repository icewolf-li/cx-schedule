# cx-schedule

基于超星学习通永久课表分享链接（无需登录鉴权）的轻量课表工具集：
- **日常主力**：标准 Agent Skill（`skills/cx-schedule/SKILL.md`），支持通过 Magpie 直接从公开 GitHub 仓库下载使用。
- **云端备用**：无状态 FastMCP 薄壳（`mcp_server.py`），零本地写盘、无图片解码重依赖（仅 `httpx` + `fastmcp`），内置可选 Bearer Token 鉴权，可直接部署到 FastMCP Cloud / Serverless。

## 仓库地址

- 公开仓库：<https://github.com/icewolf-li/cx-schedule>
- Magpie 直接下载 Skill：<https://github.com/icewolf-li/cx-schedule/tree/main/skills/cx-schedule>

## 快速使用（一键安装 & 预设提示词）

### 一键安装 Skill（日常主力）

- **CLI 一键安装**（Codex / Claude Code / Cursor 等通用 Skills CLI）：
  ```bash
  npx skills add icewolf-li/cx-schedule --skill cx-schedule
  ```
- **Magpie 直接下载**：在 Magpie「从 GitHub 下载技能」中粘贴：
  ```text
  https://github.com/icewolf-li/cx-schedule/tree/main/skills/cx-schedule
  ```

安装后在技能目录执行 `Copy-Item config.example.json config.json`，将 `source` 改为你的超星课表分享链接或本地二维码图片路径即可。

### 一键安装 MCP（云端备用）

将下面命令中的 `https://<your-app>.fastmcp.app/mcp` 替换为你部署好的 FastMCP Cloud（或自托管）MCP 地址：

- **Codex CLI**：
  ```bash
  codex mcp add cx-schedule --url https://<your-app>.fastmcp.app/mcp
  ```
  - 若使用 FastMCP Cloud 托管 OAuth，添加后运行 `codex mcp login cx-schedule` 完成登录授权。
  - 若使用自建 `CX_API_KEY`，追加 `--bearer-token-env-var CX_API_KEY`。
- **Claude Code**：
  ```bash
  claude mcp add --transport http cx-schedule https://<your-app>.fastmcp.app/mcp
  ```
  - 若使用自建 `CX_API_KEY`，追加 `--header "Authorization: Bearer <YOUR_API_KEY>"`。
- **Cursor / Windsurf / Cherry Studio 等通用 MCP JSON**：
  ```json
  {
    "mcpServers": {
      "cx-schedule": {
        "url": "https://<your-app>.fastmcp.app/mcp"
      }
    }
  }
  ```
  - 若启用 `CX_API_KEY`，在 `cx-schedule` 对象内补充 `"headers": { "Authorization": "Bearer <YOUR_API_KEY>" }`。

### 预设提示词（复制发给 AI 快速配置 MCP）

```text
帮我接入名为 `cx-schedule` 的超星课表 MCP（Streamable HTTP）：
- MCP 地址：<替换为你的地址，如 https://your-app.fastmcp.app/mcp>
- 鉴权方式：<FastMCP Cloud OAuth 登录 / 或 Bearer Token：YOUR_API_KEY>

请按当前客户端格式写入 MCP 配置，连接后调用 `get_today_schedule` 验证能否正常返回今日课表。
```

## 目录结构

```text
cx_schedule/
├── skills/
│   └── cx-schedule/          # 标准 Agent Skill（支持 Magpie 直接通过公开仓库链接下载）
│       ├── SKILL.md
│       ├── config.example.json
│       └── scripts/
│           └── query_schedule.py
├── src/cx_schedule/          # 核心课表解析包与本地 CLI
├── mcp_server.py             # 无状态云端 FastMCP 薄壳
├── fastmcp.json              # FastMCP Cloud 声明式部署配置
├── config.example.json       # 本地配置模板（个人 config.json 与二维码默认被 .gitignore 忽略）
└── pyproject.toml            # 云端核心仅 httpx + fastmcp；本地二维码解码拆分为可选 extra [qr]
```

## 1. 本地使用（CLI & 一次性解二维码）

首次需要从二维码图片提取分享链接时，安装可选的 `[qr]` 依赖（仅本地需要，云端不需要 `pillow` 和 `zxing-cpp`）：

```powershell
Copy-Item config.example.json config.json
# 将 config.json 的 source 设为本地二维码图片路径（如 QR Code.png）
uv run --extra qr cx-schedule --decode-only
```

拿到 `share_url` 后，可直接把 `source` 替换为该链接，以后日常运行不再依赖图片解码库：

```powershell
# 查询当前周（若 start_date 为空，首次成功后自动查第 1 周回填）
uv run cx-schedule

# 查询今天 / 指定日期 / 指定周
uv run cx-schedule --today --json
uv run cx-schedule --date 2026-12-09 --json
uv run cx-schedule --week 1
```

## 2. 配置文件说明 (`config.json`)

```json
{
  "start_date": "",
  "source": "https://kb.chaoxing.com/res/app/curriculum/schedule.html?curriculumUuid=YOUR_CURRICULUM_UUID",
  "last_query_time": "",
  "api_key": ""
}
```

- `start_date`：开学日期（第 1 周周一，`YYYY-MM-DD`）。为空时首次查询成功后自动查第 1 周回填。
- `source`：二维码图片文件名/路径，或解析后的超星课表分享链接。
- `last_query_time`：本地 CLI 上一次查询时间（`Asia/Shanghai` ISO-8601），每次查询后自动更新。
- `api_key`（可选）：MCP 内置 Bearer Token 鉴权密钥。留空 `""` 时不启用内置鉴权（适合本地或托管平台 OAuth 场景）。

## 3. 通过 Magpie 下载 Skill

公开仓库中的 `skills/cx-schedule/` 遵循标准 Agent Skill 规范，包含自包含的 `SKILL.md` 与 PEP 723 `uv` 脚本，可在 Magpie 中直接填入本仓库的公开链接下载 `cx-schedule` 技能，下载后在技能目录创建 `config.json` 即可使用。

**Magpie 直接下载链接（复制到 Magpie 的「从 GitHub 下载技能」输入框）：**

```text
https://github.com/icewolf-li/cx-schedule/tree/main/skills/cx-schedule
```

下载步骤：

1. 打开 Magpie，选择「添加技能 / 从 GitHub 直接下载」。
2. 粘贴上面的 Skill 链接，确认目标技能名为 `cx-schedule` 后开始下载。
3. 下载完成后，在技能目录内执行 `Copy-Item config.example.json config.json`。
4. 将 `config.json` 的 `source` 填为你的超星课表分享链接（或本地二维码图片路径），即可在对话中直接查询课表。

如果只想克隆整个仓库（含 CLI 与 FastMCP 服务端），使用仓库地址：

```bash
git clone https://github.com/icewolf-li/cx-schedule.git
cd cx-schedule
uv sync
```

## 4. 云端部署（FastMCP Cloud / Serverless）

`mcp_server.py` 为无状态薄壳，不写本地磁盘、不依赖 `pillow` / `zxing-cpp`，开机即从环境变量读取配置，开学日期自动在内存中根据超星返回的 `firstWeekDate` 缓存：

### 入口点与运行方式
- **FastMCP Cloud / Gateway**：入口填 `mcp_server.py:mcp`（仓库根目录已附带校验通过的 `fastmcp.json`，仅声明 `fastmcp` 与 `httpx` 两个轻量依赖，不安装 `pillow` / `zxing-cpp`）。
- **自托管 / Serverless ASGI**：`mcp_server.py` 同时导出无状态 HTTP ASGI 应用 `app = mcp.http_app(stateless_http=True)`，可直接运行 `uv run uvicorn mcp_server:app --host 0.0.0.0 --port 8000`（建议配合 `PYTHONDONTWRITEBYTECODE=1` 保证只读文件系统零写入）。

### 环境变量与鉴权归属
- `CX_SHARE_URL`（必填）：本地 `uv run --extra qr cx-schedule --decode-only` 解出的超星课表分享链接。
- `CX_API_KEY`（可选，也兼容 `CX_BEARER_TOKEN`，须为 ASCII）：设置后启用应用内置 Bearer Token 鉴权（请求需带 `Authorization: Bearer <CX_API_KEY>`）；留空则关闭内置鉴权。
- **鉴权归属建议（二选一）**：若使用 FastMCP Cloud 托管 OAuth / 平台鉴权，建议将 `CX_API_KEY` 留空避免双重鉴权冲突；若自托管或开启透传公网访问，务必设置 `CX_API_KEY` 并启用 HTTPS/TLS。`CX_API_KEY` 在进程启动时加载，轮换密钥后需重启/重新部署生效。
- `CX_START_DATE`（可选）：手动指定开学日期 `YYYY-MM-DD`；留空时自动根据超星 `firstWeekDate`（或第 1 周课表）在内存中缓存。

暴露的 MCP Tools：
- `get_today_schedule()`：查询今天课程（`Asia/Shanghai`）
- `get_date_schedule(target_date)`：按 `YYYY-MM-DD` 精确查询某天课程
- `get_week_schedule(week=None)`：查询指定周或当前周课表

## 5. 运行环境说明

- 开发与实测环境：Python `3.13.9`（`.python-version`）+ `uv` + `fastmcp>=2.0.0,<5.0.0` + `httpx>=0.29.0`；包声明兼容 `requires-python = ">=3.11"` 以适配不同云端镜像。
