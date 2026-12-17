# AI 日报插件 v3.0 (`astrbot_plugin_ai_daily`)

聚合国内外主流 AI 资讯媒体，支持**深浅双色图片卡片**、**每日定时推送**、**AI 智能摘要**、**关键词搜索**与**自定义 RSS**。
默认启用的 7 个大陆资讯源均已实测公开直连可用，开箱即用。

---

## ✨ v3.0 核心升级与特性

| 特性 | 说明 |
|------|------|
| 🔧 修复 WebUI 配置读取 | 正确接收 `AstrBotConfig` 注入，WebUI 全部配置项实时生效 |
| 🇨🇳 实测可用大陆源 | 移除已下线/WAF 拦截源，默认启用 量子位 / 新智元 / InfoQ / 雷峰网 / 爱范儿 / IT之家 / 钛媒体 |
| 🎯 精确词边界 AI 过滤 | 综合科技源仅保留 AI 相关文章，彻底杜绝 `email`/`html`/`daily` 等误匹配 |
| ⏱️ 部分超时容错 + 去重 | 达到总超时后保留已抓到的快速源，自动跳过慢源；支持源内及跨源去重 |
| 🎨 现代双色卡片渲染 | 全新 Dark（暗夜板岩）/ Light（暖白纸张）主题，含发布时间、域名与精简摘要 |
| ⏰ 每日定时主动推送 | 支持按会话 `/ai日报订阅` / `/ai日报退订`，到点自动推送当日早报 |
| 💾 智能 TTL 缓存 | 空结果绝不污染缓存，配置变更自动失效，AI 摘要随日报一同缓存 |
| 🔍 搜索与自定义 RSS | 新增 `/ai搜 <关键词>`、`/ai源 <名称>` 及 `custom_sources` 自定义 RSS 支持 |
| 🌐 代理与证书选项 | 支持配置 HTTP/HTTPS 代理，加速访问 OpenAI / ArXiv / HN 等国际源 |

---

## 📡 内置新闻来源

### 🇨🇳 大陆来源（默认启用前 7 个）

| Key | 媒体 | 特性 |
|-----|------|------|
| `qbitai` | ⚛️ 量子位 | 纯 AI 媒体 |
| `aiera` | 🧬 新智元 | 纯 AI 媒体 |
| `infoq_cn` | 📊 InfoQ 中文 | 自动 AI 过滤 |
| `leiphone` | ⚡ 雷峰网 | 自动 AI 过滤 |
| `ifanr` | 💡 爱范儿 | 自动 AI 过滤 |
| `ithome` | 🖥️ IT之家 | 自动 AI 过滤 |
| `tmtpost` | 🔭 钛媒体 | 自动 AI 过滤 |
| `oschina` | 🧩 开源中国 | 可选，自动 AI 过滤 |
| `solidot` | 🔩 Solidot | 可选，自动 AI 过滤 |
| `sspai` | 📱 少数派 | 可选，自动 AI 过滤 |
| `v2ex_tech` | 💬 V2EX 技术 | 可选，自动 AI 过滤 |

### 🌐 国际来源（可选，支持配置 `proxy` 加速）

`hacker_news` (Algolia AI 热帖)、`arxiv_ai`、`the_verge_ai`、`techcrunch_ai`、`openai_blog`、`google_ai`、`deepmind`、`hugging_face_blog`、`mit_tech_review`、`marktechpost`、`simonwillison`、`import_ai`

---

## 💬 指令列表

### 主要指令

| 指令 | 功能 |
|------|------|
| `/ai日报` | 获取今日完整 AI 日报（图片卡片 / 文字） |
| `/ai日报文字` | 获取带完整可点击链接的纯文字日报 |
| `/ai日报刷新` | 强制清除缓存并重新抓取 |
| `/ai日报来源` | 查看当前启用来源、缓存状态与定时状态 |
| `/ai日报订阅` | 订阅当前会话的每日定时推送 |
| `/ai日报退订` | 取消当前会话的每日定时推送 |
| `/ai日报帮助` | 查看全部指令与来源列表 |

### 检索与单源速递

| 指令 | 功能 |
|------|------|
| `/ai搜 <关键词>` | 按关键词检索今日 AI 资讯（如 `/ai搜 DeepSeek`） |
| `/ai源 <名称或key>` | 查询单个来源最新 8 条资讯（如 `/ai源 新智元`、`/ai源 openai`） |
| `/ai新闻` | 精选快讯（量子位 + 新智元 + InfoQ，每源 2 条） |
| `/量子位` | 量子位最新 8 条资讯 |
| `/新智元` | 新智元最新 8 条资讯 |
| `/hn今日ai` | Hacker News AI 高分热帖 |

---

## ⚙️ WebUI 配置说明

在 **AstrBot WebUI → 插件 → AI 日报 → 配置** 中调整：

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `enabled_sources` | list | 7 个大陆源 | 启用的内置来源 key 列表 |
| `custom_sources` | list | `[]` | 自定义 RSS，格式 `名称\|URL` 或 `名称\|URL\|ai` |
| `items_per_source` | int | `3` | 每个来源展示条数（1-10） |
| `ai_only_filter` | bool | `true` | 对综合科技媒体启用 AI 关键词过滤 |
| `render_image` | bool | `true` | 是否渲染为图片卡片（失败自动降级文字） |
| `card_theme` | string | `"dark"` | 图片主题：`dark`（暗夜）或 `light`（暖白） |
| `ai_summary` | bool | `false` | 是否在日报开头生成 AI 洞察摘要（需配置 LLM） |
| `cache_ttl_minutes` | int | `120` | 缓存有效分钟数（0 表示禁用缓存） |
| `enable_schedule` | bool | `false` | 是否开启每日定时推送 |
| `push_time` | string | `"09:00"` | 定时推送时间（24 小时制 `HH:MM`） |
| `proxy` | string | `""` | 可选 HTTP/HTTPS 代理，如 `http://127.0.0.1:7890` |
| `verify_ssl` | bool | `true` | 是否校验证书 |

### 开启每日定时推送步骤
1. 在 WebUI 配置中将 `enable_schedule` 设为 `true`，并设置 `push_time`（如 `08:30`）；
2. 在需要接收推送的群聊或私聊中发送 `/ai日报订阅`；
3. 到达设定时间后，机器人将自动推送当日 AI 早报（支持 `/ai日报退订` 随时取消）。

---

## 📦 安装与升级

将插件目录或发布包 `astrbot_plugin_ai_daily-v3.0.0.zip` 导入 AstrBot（`data/plugins/astrbot_plugin_ai_daily`），重启或重载插件即可。
- **AstrBot 版本要求**：`>= 4.9.2`
- **Python 依赖**：`aiohttp>=3.8.0`

---

## 📋 版本历史

### v3.0.0
- ✅ 修复 `__init__` 未接收 `AstrBotConfig` 导致 WebUI 配置不生效的问题
- ✅ 替换已失效的机器之心/36氪/虎嗅/极客公园 RSS，默认采用 7 个实测可用的大陆媒体源
- ✅ 新增 `custom_sources` 自定义 RSS、`/ai搜` 关键词搜索、`/ai源` 单源速递
- ✅ 新增每日定时主动推送（`enable_schedule` + `/ai日报订阅` / `/ai日报退订`）
- ✅ 新增现代暗/浅双色 HTML 卡片模板、跨源去重、发布时间与摘要提取
- ✅ 修复超时丢弃已完成源、空抓取污染缓存、HN 响应句柄泄漏、词边界误匹配等问题
- ✅ 升级 `get_ai_news` LLM Tool，支持 `source`、`keyword`、`force_refresh` 参数

### v2.1.0
- 大陆来源替换、8s/25s 超时保护

### v2.0.0
- 新增图片渲染、KV 缓存、AI 摘要、LLM Tool

---

## 📄 许可证

MIT License
