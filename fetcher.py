"""
异步新闻抓取与解析器：
- 桌面浏览器 User-Agent，避免部分站点对自定义 UA 返回 404
- XML 清洗（BOM、控制字符、裸 & 转义）与 WAF HTML 页早期识别
- 支持 RSS 2.0、Atom、RSS 1.0(RDF) 与 Hacker News Algolia/Firebase API
- 提取发布时间、域名、干净摘要，支持源内及跨源去重
- asyncio.wait 超时保护：整体超时时保留已抓到的来源，仅取消慢源
"""

import asyncio
import html
import logging
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from xml.etree import ElementTree

try:
    import aiohttp
except ImportError:  # 允许在无 aiohttp 环境下导入纯解析函数或使用测试替身
    aiohttp = None  # type: ignore[assignment]

try:
    from astrbot.api import logger
except ImportError:
    logger = logging.getLogger("astrbot_plugin_ai_daily")

from .sources import is_ai_related

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

DEFAULT_SOURCE_TIMEOUT = 10.0
DEFAULT_TOTAL_TIMEOUT = 25.0

_ATOM_NS = "http://www.w3.org/2005/Atom"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
_RDF_RSS_NS = "http://purl.org/rss/1.0/"

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_CTRL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_BARE_AMP_RE = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)")
_TITLE_NORM_RE = re.compile(r"[\W_]+", re.UNICODE)


def clean_html(text: str) -> str:
    """去除 HTML 标签/脚本，解码全部 HTML 实体并规范化空白。"""
    if not text:
        return ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", text)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def truncate_text(text: str, max_len: int = 80) -> str:
    text = (text or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def extract_domain(url: str) -> str:
    if not url:
        return ""
    try:
        netloc = urlparse(url).netloc.lower()
        return netloc[4:] if netloc.startswith("www.") else netloc
    except Exception:
        return ""


def normalize_title(title: str) -> str:
    return _TITLE_NORM_RE.sub("", (title or "").lower())


def canonical_url(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urlparse(url.strip())
        path = parsed.path.rstrip("/")
        return f"{parsed.netloc.lower()}{path}"
    except Exception:
        return url.strip().lower()


def parse_pub_time(raw: str) -> tuple[float, str]:
    """解析 RFC 2822 或 ISO 8601 时间字符串，返回 (timestamp, 展示文本)。"""
    s = (raw or "").strip()
    if not s:
        return 0.0, ""
    dt: datetime | None = None
    try:
        dt = parsedate_to_datetime(s)
    except Exception:
        dt = None

    if dt is None:
        iso_s = s[:-1] + "+00:00" if s.endswith("Z") else s
        try:
            dt = datetime.fromisoformat(iso_s)
        except Exception:
            return 0.0, ""

    try:
        local_tz = datetime.now().astimezone().tzinfo
        if dt.tzinfo is not None:
            dt = dt.astimezone(local_tz)
        now = datetime.now(local_tz)
        ts = dt.timestamp()
        if dt.date() == now.date():
            return ts, dt.strftime("%H:%M")
        return ts, dt.strftime("%m-%d %H:%M")
    except Exception:
        return 0.0, ""


def sanitize_xml(text: str) -> str:
    """清理常见导致 ElementTree 报错的字符（BOM、控制字符、未转义 &）。"""
    cleaned = (text or "").lstrip("\ufeff\r\n\t ").strip()
    cleaned = _CTRL_CHAR_RE.sub("", cleaned)
    cleaned = _BARE_AMP_RE.sub("&amp;", cleaned)
    return cleaned


def _looks_like_html_page(text: str) -> bool:
    head = (text or "").lstrip("\ufeff\r\n\t ")[:256].lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


def _extract_excerpt(raw_desc: str, title: str, max_len: int = 85) -> str:
    desc = clean_html(raw_desc)
    if not desc:
        return ""
    norm_title = normalize_title(title)
    norm_desc = normalize_title(desc)
    if not norm_desc or norm_desc == norm_title or (norm_title and norm_desc.startswith(norm_title) and len(norm_desc) <= len(norm_title) + 8):
        return ""
    return truncate_text(desc, max_len)


def _find_first_text(elem: ElementTree.Element, tags: list[str]) -> str:
    for tag in tags:
        child = elem.find(tag)
        if child is not None and child.text and child.text.strip():
            return child.text.strip()
    return ""


def _parse_atom_entries(root: ElementTree.Element, ns_prefix: str) -> list[dict]:
    parsed: list[dict] = []
    for entry in root.findall(f"{ns_prefix}entry"):
        title = clean_html(_find_first_text(entry, [f"{ns_prefix}title"]))
        if not title:
            continue

        link = ""
        links = entry.findall(f"{ns_prefix}link")
        for lk in links:
            rel = (lk.get("rel") or "alternate").lower()
            href = (lk.get("href") or lk.text or "").strip()
            if rel == "alternate" and href:
                link = href
                break
            if not link and href:
                link = href

        raw_desc = _find_first_text(
            entry,
            [f"{ns_prefix}summary", f"{ns_prefix}content"],
        )
        raw_date = _find_first_text(
            entry,
            [f"{ns_prefix}published", f"{ns_prefix}updated", f"{{{_DC_NS}}}date"],
        )
        ts, pub_str = parse_pub_time(raw_date)
        parsed.append({
            "title": title,
            "url": link,
            "summary": _extract_excerpt(raw_desc, title),
            "pub_time": pub_str,
            "timestamp": ts,
            "domain": extract_domain(link),
            "meta": "",
        })
    return parsed


def _parse_rss_items(items_iter: list[ElementTree.Element], ns_prefix: str = "") -> list[dict]:
    parsed: list[dict] = []
    for item in items_iter:
        title = clean_html(_find_first_text(item, [f"{ns_prefix}title"]))
        if not title:
            continue
        link = _find_first_text(item, [f"{ns_prefix}link", f"{ns_prefix}guid"])
        raw_desc = _find_first_text(
            item,
            [f"{ns_prefix}description", f"{{{_CONTENT_NS}}}encoded"],
        )
        raw_date = _find_first_text(
            item,
            [f"{ns_prefix}pubDate", f"{{{_DC_NS}}}date", f"{ns_prefix}published"],
        )
        ts, pub_str = parse_pub_time(raw_date)
        parsed.append({
            "title": title,
            "url": link.strip(),
            "summary": _extract_excerpt(raw_desc, title),
            "pub_time": pub_str,
            "timestamp": ts,
            "domain": extract_domain(link),
            "meta": "",
        })
    return parsed


def parse_feed_xml(
    xml_text: str,
    max_items: int = 5,
    ai_filter: bool = False,
    source_name: str = "",
) -> list[dict]:
    """解析 RSS 2.0 / Atom / RSS 1.0 XML，支持过滤与源内去重。"""
    if not xml_text or _looks_like_html_page(xml_text):
        if source_name:
            logger.warning(f"[AI日报] {source_name} 返回了 HTML 页面而非 RSS XML（可能触发验证或已下线）")
        return []

    sanitized = sanitize_xml(xml_text)
    if not sanitized:
        return []

    try:
        root = ElementTree.fromstring(sanitized)
    except ElementTree.ParseError as e:
        logger.warning(f"[AI日报] XML 解析失败 ({source_name or 'rss'}): {e}")
        return []

    tag_lower = root.tag.lower()
    if tag_lower.endswith("feed"):
        ns_prefix = f"{{{_ATOM_NS}}}" if root.tag.startswith("{") else ""
        candidates = _parse_atom_entries(root, ns_prefix)
    elif tag_lower.endswith("rdf"):
        ns_prefix = f"{{{_RDF_RSS_NS}}}" if f"{{{_RDF_RSS_NS}}}" in root.tag or root.find(f"{{{_RDF_RSS_NS}}}item") is not None else ""
        candidates = _parse_rss_items(root.findall(f"{ns_prefix}item"), ns_prefix)
    else:
        channel = root.find("channel")
        container = channel if channel is not None else root
        candidates = _parse_rss_items(container.findall("item"))

    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    results: list[dict] = []

    for item in candidates:
        if ai_filter and not is_ai_related(item["title"], item.get("summary", "")):
            continue
        t_key = normalize_title(item["title"])
        u_key = canonical_url(item["url"])
        if t_key and t_key in seen_titles:
            continue
        if u_key and u_key in seen_urls:
            continue
        if t_key:
            seen_titles.add(t_key)
        if u_key:
            seen_urls.add(u_key)
        results.append(item)
        if len(results) >= max_items:
            break

    return results


async def _fetch_rss(
    session,
    src: dict,
    max_items: int,
    apply_ai_filter: bool,
    proxy: str = "",
    source_timeout: float = DEFAULT_SOURCE_TIMEOUT,
) -> tuple[list[dict], bool]:
    """抓取并解析单个 RSS 源，返回 (条目列表, 是否请求成功)。"""
    url = src["url"]
    name = src.get("name", url)
    try:
        async with session.get(
            url,
            headers=BROWSER_HEADERS,
            proxy=proxy or None,
            timeout=aiohttp.ClientTimeout(total=source_timeout),
        ) as resp:
            if resp.status != 200:
                logger.warning(f"[AI日报] {name} HTTP {resp.status} <- {url}")
                return [], False
            text = await resp.text(errors="replace")
        use_filter = bool(apply_ai_filter and src.get("ai_filter", False))
        items = parse_feed_xml(text, max_items=max_items, ai_filter=use_filter, source_name=name)
        return items, True
    except asyncio.TimeoutError:
        logger.warning(f"[AI日报] {name} 超时 ({source_timeout}s)")
        return [], False
    except Exception as e:
        logger.warning(f"[AI日报] {name} 抓取异常: {type(e).__name__}: {e}")
        return [], False


async def _fetch_hn_item(session, sem: asyncio.Semaphore, sid: int, proxy: str = "") -> dict | None:
    async with sem:
        try:
            async with session.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                headers=BROWSER_HEADERS,
                proxy=proxy or None,
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                if resp.status != 200:
                    return None
                return await resp.json(content_type=None)
        except Exception:
            return None


async def _fetch_hn(
    session,
    max_items: int,
    proxy: str = "",
    source_timeout: float = DEFAULT_SOURCE_TIMEOUT,
) -> tuple[list[dict], bool]:
    """优先使用 HN Algolia API 单请求检索最新高分 AI 帖，失败时回退 Firebase API。"""
    algolia_url = (
        "https://hn.algolia.com/api/v1/search_by_date"
        "?query=AI+OR+LLM+OR+GPT+OR+Claude+OR+Gemini+OR+OpenAI+OR+Anthropic+OR+DeepSeek"
        "&tags=story&numericFilters=points>25&hitsPerPage=35"
    )
    try:
        async with session.get(
            algolia_url,
            headers=BROWSER_HEADERS,
            proxy=proxy or None,
            timeout=aiohttp.ClientTimeout(total=source_timeout),
        ) as resp:
            if resp.status == 200:
                payload = await resp.json(content_type=None)
                hits = payload.get("hits") or []
                items: list[dict] = []
                seen: set[str] = set()
                for hit in hits:
                    title = clean_html(hit.get("title") or "")
                    if not title or not is_ai_related(title):
                        continue
                    t_key = normalize_title(title)
                    if t_key in seen:
                        continue
                    seen.add(t_key)
                    oid = hit.get("objectID")
                    link = (hit.get("url") or "").strip() or f"https://news.ycombinator.com/item?id={oid}"
                    points = int(hit.get("points") or 0)
                    comments = int(hit.get("num_comments") or 0)
                    ts, pub_str = parse_pub_time(hit.get("created_at") or "")
                    items.append({
                        "title": title,
                        "url": link,
                        "summary": "",
                        "pub_time": pub_str,
                        "timestamp": ts,
                        "domain": extract_domain(link),
                        "meta": f"▲ {points} · {comments}评" if points else "",
                    })
                    if len(items) >= max_items:
                        break
                if items:
                    return items, True
    except Exception as e:
        logger.warning(f"[AI日报] HN Algolia 请求失败，尝试 Firebase 回退: {type(e).__name__}: {e}")

    # Firebase 回退：使用信号量与 async with 确保所有响应被安全释放
    try:
        async with session.get(
            "https://hacker-news.firebaseio.com/v0/topstories.json",
            headers=BROWSER_HEADERS,
            proxy=proxy or None,
            timeout=aiohttp.ClientTimeout(total=source_timeout),
        ) as resp:
            if resp.status != 200:
                return [], False
            story_ids = await resp.json(content_type=None)

        sem = asyncio.Semaphore(10)
        tasks = [_fetch_hn_item(session, sem, sid, proxy=proxy) for sid in (story_ids or [])[:45]]
        stories = await asyncio.gather(*tasks, return_exceptions=True)

        items = []
        for data in stories:
            if not isinstance(data, dict):
                continue
            title = clean_html(data.get("title") or "")
            if not title or not is_ai_related(title):
                continue
            link = (data.get("url") or "").strip() or f"https://news.ycombinator.com/item?id={data.get('id')}"
            score = int(data.get("score") or 0)
            descendants = int(data.get("descendants") or 0)
            items.append({
                "title": title,
                "url": link,
                "summary": "",
                "pub_time": "",
                "timestamp": float(data.get("time") or 0),
                "domain": extract_domain(link),
                "meta": f"▲ {score} · {descendants}评" if score else "",
            })
            if len(items) >= max_items:
                break
        return items, True
    except Exception as e:
        logger.warning(f"[AI日报] HN Firebase 回退失败: {type(e).__name__}: {e}")
        return [], False


async def _fetch_one_source(
    session,
    key: str,
    src: dict,
    items_per_source: int,
    ai_only_filter: bool,
    proxy: str,
    source_timeout: float,
) -> tuple[str, list[dict], bool]:
    # 多抓几条候选以便后续跨源去重后仍能补足条数
    fetch_limit = min(max(items_per_source + 3, items_per_source), 15)
    if src.get("type") == "hn_api":
        items, ok = await _fetch_hn(session, fetch_limit, proxy=proxy, source_timeout=source_timeout)
    else:
        items, ok = await _fetch_rss(
            session,
            src,
            max_items=fetch_limit,
            apply_ai_filter=ai_only_filter,
            proxy=proxy,
            source_timeout=source_timeout,
        )
    return key, items, ok


def _dedupe_cross_sources(
    raw_by_source: dict[str, list[dict]],
    source_keys: list[str],
    items_per_source: int,
) -> dict[str, list[dict]]:
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    deduped: dict[str, list[dict]] = {}

    for key in source_keys:
        out_items: list[dict] = []
        for item in raw_by_source.get(key, []):
            t_key = normalize_title(item.get("title", ""))
            u_key = canonical_url(item.get("url", ""))
            if t_key and t_key in seen_titles:
                continue
            if u_key and u_key in seen_urls:
                continue
            if t_key:
                seen_titles.add(t_key)
            if u_key:
                seen_urls.add(u_key)
            out_items.append(item)
            if len(out_items) >= items_per_source:
                break
        deduped[key] = out_items

    return deduped


async def fetch_all_news(
    source_keys: list[str],
    all_sources: dict[str, dict],
    items_per_source: int = 3,
    ai_only_filter: bool = True,
    proxy: str = "",
    verify_ssl: bool = True,
    source_timeout: float = DEFAULT_SOURCE_TIMEOUT,
    total_timeout: float = DEFAULT_TOTAL_TIMEOUT,
) -> tuple[dict[str, list[dict]], list[str]]:
    """并发抓取所有指定来源，整体超时时保留已完成来源的数据，并返回 (结果字典, 失败来源key列表)。"""
    if aiohttp is None:
        raise RuntimeError("缺少 aiohttp 依赖，请先执行 pip install aiohttp>=3.8.0")

    valid_keys = [k for k in source_keys if k in all_sources]
    raw_result: dict[str, list[dict]] = {k: [] for k in valid_keys}
    failed_sources: list[str] = []
    if not valid_keys:
        return raw_result, failed_sources

    connector = aiohttp.TCPConnector(limit=16, ssl=None if verify_ssl else False)
    async with aiohttp.ClientSession(connector=connector) as session:
        task_to_key: dict[asyncio.Task, str] = {}
        for key in valid_keys:
            task = asyncio.create_task(
                _fetch_one_source(
                    session=session,
                    key=key,
                    src=all_sources[key],
                    items_per_source=items_per_source,
                    ai_only_filter=ai_only_filter,
                    proxy=proxy,
                    source_timeout=source_timeout,
                )
            )
            task_to_key[task] = key

        done, pending = await asyncio.wait(task_to_key.keys(), timeout=total_timeout)

        for task in done:
            key = task_to_key[task]
            try:
                _, items, ok = task.result()
                raw_result[key] = items
                if not ok:
                    failed_sources.append(key)
            except Exception as e:
                logger.warning(f"[AI日报] 来源 {key} 处理异常: {e}")
                failed_sources.append(key)

        if pending:
            logger.warning(f"[AI日报] 整体抓取达到 {total_timeout}s 上限，{len(pending)} 个慢源已跳过")
            for task in pending:
                failed_sources.append(task_to_key[task])
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    deduped = _dedupe_cross_sources(raw_result, valid_keys, items_per_source)
    return deduped, failed_sources
