"""
日报渲染模块：
- 现代编辑风暗夜板岩（dark）/ 暖白纸张（light）双主题 HTML 卡片模板
- 纯文字格式化输出与面向 LLM Tool 的精简 Markdown 输出
"""

from datetime import datetime

from .fetcher import truncate_text

_WEEKDAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

_THEMES = {
    "dark": {
        "page_bg": "#0b1120",
        "card_bg": "#111827",
        "card_border": "rgba(148, 163, 184, 0.16)",
        "header_border": "rgba(148, 163, 184, 0.14)",
        "badge_bg": "rgba(56, 189, 248, 0.14)",
        "badge_fg": "#38bdf8",
        "title_fg": "#f8fafc",
        "subtitle_fg": "#94a3b8",
        "pill_bg": "rgba(255, 255, 255, 0.06)",
        "pill_fg": "#cbd5e1",
        "summary_bg": "rgba(56, 189, 248, 0.08)",
        "summary_border": "#38bdf8",
        "summary_title": "#7dd3fc",
        "summary_fg": "#e2e8f0",
        "section_bg": "rgba(255, 255, 255, 0.025)",
        "section_border": "rgba(148, 163, 184, 0.12)",
        "item_border": "rgba(148, 163, 184, 0.10)",
        "index_bg": "rgba(148, 163, 184, 0.14)",
        "index_fg": "#cbd5e1",
        "headline_fg": "#f1f5f9",
        "excerpt_fg": "#94a3b8",
        "meta_fg": "#64748b",
        "meta_pill_bg": "rgba(249, 115, 22, 0.14)",
        "meta_pill_fg": "#fb923c",
        "footer_fg": "#64748b",
    },
    "light": {
        "page_bg": "#f3f1ec",
        "card_bg": "#ffffff",
        "card_border": "#e5e7eb",
        "header_border": "#e5e7eb",
        "badge_bg": "#eff6ff",
        "badge_fg": "#2563eb",
        "title_fg": "#111827",
        "subtitle_fg": "#6b7280",
        "pill_bg": "#f3f4f6",
        "pill_fg": "#374151",
        "summary_bg": "#f0f9ff",
        "summary_border": "#0284c7",
        "summary_title": "#0369a1",
        "summary_fg": "#1e293b",
        "section_bg": "#fafafa",
        "section_border": "#e5e7eb",
        "item_border": "#eeeeee",
        "index_bg": "#e5e7eb",
        "index_fg": "#374151",
        "headline_fg": "#111827",
        "excerpt_fg": "#4b5563",
        "meta_fg": "#6b7280",
        "meta_pill_bg": "#fff7ed",
        "meta_pill_fg": "#c2410c",
        "footer_fg": "#6b7280",
    },
}


def _build_html_template(p: dict[str, str]) -> str:
    return f"""
<div style="
  box-sizing: border-box;
  width: 720px;
  padding: 24px;
  background: {p['page_bg']};
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', system-ui, -apple-system, sans-serif;
  color: {p['headline_fg']};
">
  <div style="
    background: {p['card_bg']};
    border: 1px solid {p['card_border']};
    border-radius: 16px;
    padding: 28px 28px 22px 28px;
  ">
    <!-- 顶部报头 -->
    <div style="
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      padding-bottom: 18px;
      margin-bottom: 20px;
      border-bottom: 1px solid {p['header_border']};
    ">
      <div>
        <div style="
          display: inline-block;
          font-size: 11px;
          font-weight: 700;
          letter-spacing: 1.2px;
          padding: 3px 9px;
          border-radius: 999px;
          background: {p['badge_bg']};
          color: {p['badge_fg']};
          margin-bottom: 8px;
        ">{{{{ badge }}}}</div>
        <div style="font-size: 24px; font-weight: 800; line-height: 1.25; color: {p['title_fg']};">
          {{{{ title }}}}
        </div>
        <div style="font-size: 13px; color: {p['subtitle_fg']}; margin-top: 6px;">
          {{{{ date }}}} · {{{{ weekday }}}} · 更新于 {{{{ time }}}}
        </div>
      </div>
      <div style="display: flex; flex-direction: column; align-items: flex-end; gap: 6px;">
        <div style="
          font-size: 12px; font-weight: 600;
          padding: 4px 10px; border-radius: 8px;
          background: {p['pill_bg']}; color: {p['pill_fg']};
        ">共 {{{{ total }}}} 条资讯</div>
        <div style="
          font-size: 12px; font-weight: 500;
          padding: 4px 10px; border-radius: 8px;
          background: {p['pill_bg']}; color: {p['subtitle_fg']};
        ">{{{{ source_count }}}} 个信息源</div>
      </div>
    </div>

    <!-- AI 洞察摘要（可选） -->
    {{% if summary %}}
    <div style="
      background: {p['summary_bg']};
      border-left: 3px solid {p['summary_border']};
      border-radius: 0 10px 10px 0;
      padding: 13px 16px;
      margin-bottom: 20px;
    ">
      <div style="
        font-size: 12px; font-weight: 700;
        color: {p['summary_title']};
        margin-bottom: 6px;
        letter-spacing: 0.5px;
      ">✨ AI 今日洞察</div>
      <div style="
        font-size: 13.5px;
        line-height: 1.65;
        color: {p['summary_fg']};
        white-space: pre-line;
      ">{{{{ summary }}}}</div>
    </div>
    {{% endif %}}

    <!-- 分来源资讯卡片 -->
    {{% for src in sources %}}
    <div style="
      background: {p['section_bg']};
      border: 1px solid {p['section_border']};
      border-radius: 12px;
      padding: 14px 16px 6px 16px;
      margin-bottom: 14px;
    ">
      <div style="
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 10px;
      ">
        <div style="display: flex; align-items: center; gap: 8px;">
          <span style="
            display: inline-block;
            width: 4px; height: 15px;
            border-radius: 2px;
            background: {{{{ src.color }}}};
          "></span>
          <span style="font-size: 15px;">{{{{ src.emoji }}}}</span>
          <span style="font-size: 14.5px; font-weight: 700; color: {p['title_fg']};">{{{{ src.name }}}}</span>
        </div>
        <span style="
          font-size: 11px; font-weight: 600;
          padding: 2px 8px; border-radius: 999px;
          background: {p['pill_bg']}; color: {p['subtitle_fg']};
        ">{{{{ src.items|length }}}} 条</span>
      </div>

      {{% for item in src.items %}}
      <div style="
        display: flex;
        align-items: flex-start;
        gap: 10px;
        padding: 9px 0;
        {{% if not loop.last %}}border-bottom: 1px solid {p['item_border']};{{% endif %}}
      ">
        <div style="
          flex-shrink: 0;
          min-width: 22px; height: 20px;
          line-height: 20px; text-align: center;
          font-size: 11px; font-weight: 700;
          border-radius: 6px;
          background: {p['index_bg']};
          color: {p['index_fg']};
          margin-top: 2px;
        ">{{{{ '%02d'|format(loop.index) }}}}</div>
        <div style="flex: 1; min-width: 0;">
          <div style="
            font-size: 14px;
            font-weight: 600;
            line-height: 1.48;
            color: {p['headline_fg']};
            word-break: break-word;
          ">{{{{ item.title }}}}</div>
          {{% if item.summary %}}
          <div style="
            font-size: 12.5px;
            line-height: 1.5;
            color: {p['excerpt_fg']};
            margin-top: 4px;
            word-break: break-word;
          ">{{{{ item.summary }}}}</div>
          {{% endif %}}
          {{% if item.domain or item.pub_time or item.meta %}}
          <div style="
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 5px;
            font-size: 11px;
            color: {p['meta_fg']};
          ">
            {{% if item.domain %}}<span>{{{{ item.domain }}}}</span>{{% endif %}}
            {{% if item.pub_time %}}<span>· {{{{ item.pub_time }}}}</span>{{% endif %}}
            {{% if item.meta %}}<span style="
              padding: 1px 6px;
              border-radius: 4px;
              background: {p['meta_pill_bg']};
              color: {p['meta_pill_fg']};
              font-weight: 600;
            ">{{{{ item.meta }}}}</span>{{% endif %}}
          </div>
          {{% endif %}}
        </div>
      </div>
      {{% endfor %}}
    </div>
    {{% endfor %}}

    <!-- 页脚 -->
    <div style="
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-top: 10px;
      padding-top: 12px;
      border-top: 1px solid {p['header_border']};
      font-size: 11px;
      color: {p['footer_fg']};
    ">
      <span>AstrBot · AI 日报 v3.0 · 发送 /ai日报文字 获取可点击链接</span>
      <span>{{% if failed_count > 0 %}}另有 {{{{ failed_count }}}} 个来源暂不可用{{% else %}}全源状态正常{{% endif %}}</span>
    </div>
  </div>
</div>
""".strip()


DARK_HTML_TMPL = _build_html_template(_THEMES["dark"])
LIGHT_HTML_TMPL = _build_html_template(_THEMES["light"])


def get_html_template(theme: str = "dark") -> str:
    return LIGHT_HTML_TMPL if (theme or "").lower() == "light" else DARK_HTML_TMPL


def _weekday_label(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return _WEEKDAYS_ZH[dt.weekday()]
    except Exception:
        return ""


def build_render_data(
    news_data: dict[str, list[dict]],
    date_str: str,
    source_keys: list[str],
    all_sources: dict[str, dict],
    summary: str = "",
    title: str = "AI 资讯日报",
    badge: str = "AI DAILY BRIEFING",
    failed_count: int = 0,
) -> dict:
    """构建传递给 Jinja2 HTML 模板的渲染上下文。"""
    sources_data = []
    total = 0
    for key in source_keys:
        src = all_sources.get(key)
        if not src:
            continue
        items = news_data.get(key, [])
        if not items:
            continue
        sources_data.append({
            "key": key,
            "emoji": src.get("emoji", "📰"),
            "name": src.get("name", key),
            "color": src.get("color", "#3b82f6"),
            "items": items,
        })
        total += len(items)

    return {
        "title": title,
        "badge": badge,
        "date": date_str,
        "weekday": _weekday_label(date_str),
        "time": datetime.now().strftime("%H:%M"),
        "total": total,
        "source_count": len(sources_data),
        "summary": (summary or "").strip(),
        "sources": sources_data,
        "failed_count": max(0, int(failed_count)),
    }


def format_text(
    news_data: dict[str, list[dict]],
    date_str: str,
    source_keys: list[str],
    all_sources: dict[str, dict],
    summary: str = "",
    title: str = "AI 日报",
    failed_count: int = 0,
) -> str:
    """格式化带可点击链接的纯文本日报。"""
    lines = [f"📰 {title} · {date_str}"]
    if summary:
        lines.append(f"\n✨ AI 今日洞察：\n{summary.strip()}")
    lines.append("=" * 30)

    total = 0
    active_sources = 0
    for key in source_keys:
        src = all_sources.get(key)
        if not src:
            continue
        items = news_data.get(key, [])
        if not items:
            continue
        active_sources += 1
        lines.append(f"\n{src.get('emoji', '📰')} 【{src.get('name', key)}】")
        for i, item in enumerate(items, 1):
            suffix_parts = []
            if item.get("pub_time"):
                suffix_parts.append(item["pub_time"])
            if item.get("meta"):
                suffix_parts.append(item["meta"])
            suffix = f" ({' · '.join(suffix_parts)})" if suffix_parts else ""
            lines.append(f"  {i}. {truncate_text(item.get('title', ''), 76)}{suffix}")
            if item.get("url"):
                lines.append(f"     🔗 {item['url']}")
        total += len(items)

    lines.append("\n" + "=" * 30)
    footer = f"📊 共 {total} 条资讯（{active_sources} 个来源）"
    if failed_count > 0:
        footer += f" | 另有 {failed_count} 个源暂不可用"
    lines.append(footer)
    lines.append("💡 发送 /ai搜 <关键词> 可检索今日资讯，/ai日报帮助 查看全部指令")
    return "\n".join(lines)


def format_for_llm(
    news_data: dict[str, list[dict]],
    date_str: str,
    source_keys: list[str],
    all_sources: dict[str, dict],
) -> str:
    """面向 LLM Tool 返回的精简高信息密度文本（无装饰性横幅）。"""
    lines = [f"AI 资讯汇总 ({date_str}):"]
    total = 0
    for key in source_keys:
        src = all_sources.get(key)
        if not src:
            continue
        items = news_data.get(key, [])
        if not items:
            continue
        name = src.get("name", key)
        for item in items:
            total += 1
            time_part = f" [{item['pub_time']}]" if item.get("pub_time") else ""
            meta_part = f" ({item['meta']})" if item.get("meta") else ""
            url_part = f" - {item['url']}" if item.get("url") else ""
            lines.append(f"- [{name}]{time_part} {item.get('title', '')}{meta_part}{url_part}")
    if total == 0:
        return f"暂无 {date_str} 的匹配 AI 资讯。"
    return "\n".join(lines)
