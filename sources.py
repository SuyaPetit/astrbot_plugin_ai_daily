"""
新闻来源配置、自定义源解析、AI 关键词过滤与来源名称解析。
"""

import re

# ──────────────────────────────────────────────
# 内置新闻来源（均已实测公开 RSS/API 可用性）
# ──────────────────────────────────────────────

NEWS_SOURCES: dict[str, dict] = {
    # ── 大陆来源（region = "cn"）────────────────
    "qbitai": {
        "name": "量子位",
        "url": "https://www.qbitai.com/feed",
        "type": "rss",
        "ai_filter": False,
        "emoji": "⚛️",
        "color": "#3b82f6",
        "region": "cn",
    },
    "aiera": {
        "name": "新智元",
        "url": "https://www.aiera.com.cn/feed",
        "type": "rss",
        "ai_filter": False,
        "emoji": "🧬",
        "color": "#6366f1",
        "region": "cn",
    },
    "infoq_cn": {
        "name": "InfoQ 中文",
        "url": "https://www.infoq.cn/feed",
        "type": "rss",
        "ai_filter": True,
        "emoji": "📊",
        "color": "#8b5cf6",
        "region": "cn",
    },
    "leiphone": {
        "name": "雷峰网",
        "url": "https://www.leiphone.com/feed",
        "type": "rss",
        "ai_filter": True,
        "emoji": "⚡",
        "color": "#f59e0b",
        "region": "cn",
    },
    "ifanr": {
        "name": "爱范儿",
        "url": "https://www.ifanr.com/feed",
        "type": "rss",
        "ai_filter": True,
        "emoji": "💡",
        "color": "#10b981",
        "region": "cn",
    },
    "ithome": {
        "name": "IT之家",
        "url": "https://www.ithome.com/rss/",
        "type": "rss",
        "ai_filter": True,
        "emoji": "🖥️",
        "color": "#ef4444",
        "region": "cn",
    },
    "tmtpost": {
        "name": "钛媒体",
        "url": "https://www.tmtpost.com/rss",
        "type": "rss",
        "ai_filter": True,
        "emoji": "🔭",
        "color": "#06b6d4",
        "region": "cn",
    },
    "oschina": {
        "name": "开源中国",
        "url": "https://www.oschina.net/news/rss",
        "type": "rss",
        "ai_filter": True,
        "emoji": "🧩",
        "color": "#22c55e",
        "region": "cn",
    },
    "solidot": {
        "name": "Solidot",
        "url": "https://www.solidot.org/index.rss",
        "type": "rss",
        "ai_filter": True,
        "emoji": "🔩",
        "color": "#64748b",
        "region": "cn",
    },
    "sspai": {
        "name": "少数派",
        "url": "https://sspai.com/feed",
        "type": "rss",
        "ai_filter": True,
        "emoji": "📱",
        "color": "#d71a1b",
        "region": "cn",
    },
    "v2ex_tech": {
        "name": "V2EX 技术",
        "url": "https://www.v2ex.com/feed/tab/tech.xml",
        "type": "rss",
        "ai_filter": True,
        "emoji": "💬",
        "color": "#94a3b8",
        "region": "cn",
    },
    # ── 国际来源（region = "intl"）───────────────
    "hacker_news": {
        "name": "Hacker News AI精选",
        "url": "https://hn.algolia.com/api/v1/search_by_date",
        "type": "hn_api",
        "ai_filter": True,
        "emoji": "🔶",
        "color": "#f97316",
        "region": "intl",
    },
    "arxiv_ai": {
        "name": "ArXiv CS.AI",
        "url": "https://rss.arxiv.org/rss/cs.AI",
        "type": "rss",
        "ai_filter": False,
        "emoji": "📄",
        "color": "#dc2626",
        "region": "intl",
    },
    "the_verge_ai": {
        "name": "The Verge AI",
        "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        "type": "rss",
        "ai_filter": False,
        "emoji": "🔷",
        "color": "#fb7185",
        "region": "intl",
    },
    "techcrunch_ai": {
        "name": "TechCrunch AI",
        "url": "https://techcrunch.com/category/artificial-intelligence/feed/",
        "type": "rss",
        "ai_filter": False,
        "emoji": "📰",
        "color": "#16a34a",
        "region": "intl",
    },
    "openai_blog": {
        "name": "OpenAI Blog",
        "url": "https://openai.com/blog/rss.xml",
        "type": "rss",
        "ai_filter": False,
        "emoji": "🤖",
        "color": "#10a37f",
        "region": "intl",
    },
    "google_ai": {
        "name": "Google AI Blog",
        "url": "https://blog.google/technology/ai/rss/",
        "type": "rss",
        "ai_filter": False,
        "emoji": "✨",
        "color": "#4285f4",
        "region": "intl",
    },
    "deepmind": {
        "name": "Google DeepMind",
        "url": "https://deepmind.google/blog/rss.xml",
        "type": "rss",
        "ai_filter": False,
        "emoji": "🧠",
        "color": "#2563eb",
        "region": "intl",
    },
    "hugging_face_blog": {
        "name": "Hugging Face Blog",
        "url": "https://huggingface.co/blog/feed.xml",
        "type": "rss",
        "ai_filter": False,
        "emoji": "🤗",
        "color": "#eab308",
        "region": "intl",
    },
    "mit_tech_review": {
        "name": "MIT Tech Review",
        "url": "https://www.technologyreview.com/feed/",
        "type": "rss",
        "ai_filter": True,
        "emoji": "🔬",
        "color": "#a855f7",
        "region": "intl",
    },
    "marktechpost": {
        "name": "MarkTechPost",
        "url": "https://www.marktechpost.com/feed/",
        "type": "rss",
        "ai_filter": False,
        "emoji": "🧪",
        "color": "#0ea5e9",
        "region": "intl",
    },
    "simonwillison": {
        "name": "Simon Willison",
        "url": "https://simonwillison.net/atom/everything/",
        "type": "rss",
        "ai_filter": True,
        "emoji": "🛠️",
        "color": "#14b8a6",
        "region": "intl",
    },
    "import_ai": {
        "name": "Import AI",
        "url": "https://importai.substack.com/feed",
        "type": "rss",
        "ai_filter": False,
        "emoji": "📬",
        "color": "#ec4899",
        "region": "intl",
    },
}

# 默认启用的大陆来源（全部实测 HTTP 200 + 有效 RSS XML）
DEFAULT_CN_SOURCES: list[str] = [
    "qbitai",
    "aiera",
    "infoq_cn",
    "leiphone",
    "ifanr",
    "ithome",
    "tmtpost",
]

# v2.1 中已失效并移除的来源提示，便于旧版升级用户排查
LEGACY_REMOVED_SOURCES: dict[str, str] = {
    "jiqizhixin": "官方 RSS 已关闭（仅返回数据服务说明页），建议改用 aiera（新智元）或通过 custom_sources 配置自建 RSSHub",
    "36kr_ai": "官方 RSS 已开启页面验证码拦截，建议通过 custom_sources 配置自建 RSSHub",
    "huxiu": "官方 RSS 已开启阿里云滑动验证码拦截，无法直接抓取",
    "geekpark": "官方 RSS 返回 403 Forbidden，已从内置来源移除",
    "venturebeat_ai": "RSS 接口返回 429 限流，已替换为 TechCrunch AI / MarkTechPost",
}

# 常用别名映射（用于 /ai源 和 LLM Tool）
SOURCE_ALIASES: dict[str, str] = {
    "hn": "hacker_news",
    "hackernews": "hacker_news",
    "arxiv": "arxiv_ai",
    "openai": "openai_blog",
    "hf": "hugging_face_blog",
    "huggingface": "hugging_face_blog",
    "verge": "the_verge_ai",
    "theverge": "the_verge_ai",
    "techcrunch": "techcrunch_ai",
    "mit": "mit_tech_review",
    "infoq": "infoq_cn",
    "v2ex": "v2ex_tech",
    "it之家": "ithome",
}

# 精确词边界 AI 关键词匹配：中文术语直接匹配，英文缩写与产品名使用 \b 词边界避免误匹配
AI_KEYWORD_RE = re.compile(
    r"(?:"
    r"人工智能|大模型|大语言模型|语言模型|智能体|具身智能|算力|多模态|机器学习|深度学习|神经网络|"
    r"生成式|文生图|文生视频|图生视频|语音模型|推理模型|开源模型|模型训练|微调|芯片|英伟达|"
    r"智谱|通义|千问|豆包|元宝|文心|混元|星火|月之暗面|阶跃星辰|零一万物|百川|商汤|旷视|"
    r"宇树|机器人|自动驾驶|智驾"
    r"|"
    r"\b(?:"
    r"ai|agi|aigc|llm|llms|vlm|gpt(?:-\d[\w.]*)?|chatgpt|openai|claude|anthropic|"
    r"gemini|deepmind|deepseek|qwen|kimi|minimax|llama|mistral|grok|xai|sora|seedance|"
    r"midjourney|flux|copilot|cursor|windsurf|codex|agent|agents|mcp|rag|"
    r"nvidia|cuda|gpu|npu|tpu|transformer|diffusion|hugging\s*face|pytorch|tensorflow|"
    r"vllm|ollama|manus|openclaw|machine\s+learning|deep\s+learning|neural\s+network|fine-?tuning"
    r")\b"
    r")",
    re.IGNORECASE,
)


def is_ai_related(title: str, summary: str = "") -> bool:
    """判断标题（必要时辅以短摘要）是否与 AI 相关，避免 email/html/daily 等误匹配。"""
    if not title:
        return False
    if AI_KEYWORD_RE.search(title):
        return True
    if summary and len(title.strip()) < 16:
        return bool(AI_KEYWORD_RE.search(summary[:120]))
    return False


def parse_custom_sources(raw_list: list | None) -> dict[str, dict]:
    """解析用户配置的自定义 RSS 来源。

    支持格式：
      - "名称|https://example.com/feed"
      - "名称|https://example.com/feed|ai"  （末尾 |ai 表示启用 AI 关键词过滤）
    """
    custom: dict[str, dict] = {}
    if not raw_list or not isinstance(raw_list, list):
        return custom

    idx = 0
    for entry in raw_list:
        if not isinstance(entry, str):
            continue
        parts = [p.strip() for p in entry.split("|")]
        if len(parts) < 2:
            continue
        name, url = parts[0], parts[1]
        if not name or not url.startswith(("http://", "https://")):
            continue
        ai_filter = len(parts) >= 3 and parts[2].lower() in ("ai", "1", "true", "yes", "filter")
        idx += 1
        key = f"custom_{idx}"
        custom[key] = {
            "name": name[:24],
            "url": url,
            "type": "rss",
            "ai_filter": ai_filter,
            "emoji": "📌",
            "color": "#0ea5e9",
            "region": "custom",
        }
    return custom


def resolve_source_key(query: str, all_sources: dict[str, dict]) -> str | None:
    """按 key、别名或显示名称模糊匹配单个新闻源 key。"""
    q = (query or "").strip()
    if not q:
        return None
    q_lower = q.lower()

    if q_lower in all_sources:
        return q_lower
    if q_lower in SOURCE_ALIASES and SOURCE_ALIASES[q_lower] in all_sources:
        return SOURCE_ALIASES[q_lower]

    for key, src in all_sources.items():
        if src.get("name", "").lower() == q_lower:
            return key

    for key, src in all_sources.items():
        name_lower = src.get("name", "").lower()
        if q_lower in key.lower() or q_lower in name_lower:
            return key

    return None
