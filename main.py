"""
AstrBot AI 日报插件 v3.0.0
- 修复 WebUI 配置注入：正确接收 AstrBotConfig
- 全新实测可用的大陆优先来源（量子位、新智元、InfoQ、雷峰网、爱范儿、IT之家、钛媒体等）
- 支持自定义 RSS 源、词边界 AI 过滤、跨源去重、部分超时容错
- 支持深/浅双色现代卡片渲染、智能 TTL 缓存（含 AI 摘要缓存）、每日定时推送、关键词搜索
"""

import asyncio
import hashlib
import json
import re
import time
from datetime import date, datetime

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star

from .fetcher import fetch_all_news
from .renderer import build_render_data, format_for_llm, format_text, get_html_template
from .sources import (
    DEFAULT_CN_SOURCES,
    LEGACY_REMOVED_SOURCES,
    NEWS_SOURCES,
    parse_custom_sources,
    resolve_source_key,
)

_KV_CACHE_KEY = "ai_daily_cache_v3"
_KV_SUBSCRIBERS_KEY = "ai_daily_subscribers"
_KV_LAST_PUSH_KEY = "ai_daily_last_push_date"
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class AiDailyPlugin(Star):
    """AI 日报插件 v3.0 - 大陆优先多源聚合"""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        self._fetch_lock = asyncio.Lock()
        self._scheduler_task: asyncio.Task | None = None
        self._warned_legacy: set[str] = set()
        self._ensure_scheduler_started()

    # ── 生命周期 ───────────────────────────────

    async def initialize(self):
        self._ensure_scheduler_started()

    def _ensure_scheduler_started(self) -> None:
        if self._scheduler_task is not None and not self._scheduler_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
            self._scheduler_task = loop.create_task(self._scheduler_loop())
        except RuntimeError:
            pass

    async def terminate(self):
        if self._scheduler_task is not None and not self._scheduler_task.done():
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
        self._scheduler_task = None
        logger.info("[AI日报] 插件已卸载")

    # ── 配置读取 ───────────────────────────────

    def _cfg(self, key: str, default=None):
        try:
            if isinstance(self.config, dict) or hasattr(self.config, "get"):
                val = self.config.get(key, default)
                return default if val is None else val
        except Exception:
            pass
        return default

    def _custom_sources(self) -> dict[str, dict]:
        return parse_custom_sources(self._cfg("custom_sources", []))

    def _all_sources(self) -> dict[str, dict]:
        merged = dict(NEWS_SOURCES)
        merged.update(self._custom_sources())
        return merged

    def _enabled_sources(self) -> list[str]:
        all_sources = self._all_sources()
        raw_cfg = self._cfg("enabled_sources", None)
        valid: list[str] = []

        if isinstance(raw_cfg, list) and len(raw_cfg) > 0:
            for item in raw_cfg:
                key = str(item).strip()
                if key in all_sources and key not in valid:
                    valid.append(key)
                elif key in LEGACY_REMOVED_SOURCES and key not in self._warned_legacy:
                    self._warned_legacy.add(key)
                    logger.warning(f"[AI日报] 来源 '{key}' 已下线：{LEGACY_REMOVED_SOURCES[key]}")
        else:
            valid = list(DEFAULT_CN_SOURCES)

        if not valid:
            valid = list(DEFAULT_CN_SOURCES)

        # 自动启用用户在 custom_sources 中添加的自定义源
        for ckey in self._custom_sources():
            if ckey not in valid:
                valid.append(ckey)

        return valid

    def _items_per_source(self) -> int:
        try:
            return max(1, min(10, int(self._cfg("items_per_source", 3))))
        except (TypeError, ValueError):
            return 3

    def _ai_only_filter(self) -> bool:
        return bool(self._cfg("ai_only_filter", True))

    def _render_image(self) -> bool:
        return bool(self._cfg("render_image", True))

    def _card_theme(self) -> str:
        theme = str(self._cfg("card_theme", "dark")).strip().lower()
        return "light" if theme == "light" else "dark"

    def _ai_summary(self) -> bool:
        return bool(self._cfg("ai_summary", False))

    def _cache_ttl_minutes(self) -> int:
        try:
            return max(0, min(1440, int(self._cfg("cache_ttl_minutes", 120))))
        except (TypeError, ValueError):
            return 120

    def _proxy(self) -> str:
        return str(self._cfg("proxy", "") or "").strip()

    def _verify_ssl(self) -> bool:
        return bool(self._cfg("verify_ssl", True))

    def _enable_schedule(self) -> bool:
        return bool(self._cfg("enable_schedule", False))

    def _push_time(self) -> str:
        raw = str(self._cfg("push_time", "09:00") or "09:00").strip()
        m = _TIME_RE.match(raw)
        if not m:
            return "09:00"
        return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"

    # ── 缓存管理 ───────────────────────────────

    def _config_hash(
        self,
        enabled: list[str],
        items_per_source: int,
        ai_only_filter: bool,
        all_sources: dict[str, dict],
    ) -> str:
        payload = {
            "enabled": enabled,
            "items": items_per_source,
            "filter": ai_only_filter,
            "custom": {k: all_sources[k]["url"] for k in enabled if k.startswith("custom_") and k in all_sources},
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:12]

    async def _read_cache(self) -> dict | None:
        try:
            data = await self.get_kv_data(_KV_CACHE_KEY, None)
            return data if isinstance(data, dict) else None
        except Exception as e:
            logger.warning(f"[AI日报] KV 缓存读取失败: {e}")
            return None

    async def _write_cache(self, payload: dict) -> None:
        try:
            await self.put_kv_data(_KV_CACHE_KEY, payload)
        except Exception as e:
            logger.warning(f"[AI日报] KV 缓存写入失败: {e}")

    # ── AI 摘要 ────────────────────────────────

    async def _resolve_provider_id(self, umo: str | None = None) -> str:
        if umo:
            try:
                pid = await self.context.get_current_chat_provider_id(umo=umo)
                if pid:
                    return pid
            except Exception:
                pass
        try:
            provider = self.context.get_using_provider(umo=umo)
            if provider and hasattr(provider, "meta"):
                return provider.meta().id
        except Exception:
            pass
        return ""

    async def _generate_summary(
        self,
        news_data: dict[str, list[dict]],
        enabled: list[str],
        all_sources: dict[str, dict],
        umo: str | None = None,
    ) -> str:
        try:
            provider_id = await self._resolve_provider_id(umo)
            if not provider_id:
                return ""
            headlines: list[str] = []
            for key in enabled:
                src_name = all_sources.get(key, {}).get("name", key)
                for item in news_data.get(key, [])[:2]:
                    headlines.append(f"- [{src_name}] {item.get('title', '')}")
            if not headlines:
                return ""

            prompt = (
                "以下是今日 AI 领域最新资讯标题，请用中文提炼 3 条核心要点（总字数不超过 160 字），"
                "每条一行以「• 」开头，突出最重要的模型发布、技术突破或行业动态：\n\n"
                + "\n".join(headlines[:24])
            )
            llm_resp = await self.context.llm_generate(
                chat_provider_id=provider_id,
                prompt=prompt,
            )
            return (llm_resp.completion_text or "").strip() if llm_resp else ""
        except Exception as e:
            logger.warning(f"[AI日报] AI 摘要生成失败: {e}")
            return ""

    # ── 核心数据获取 ───────────────────────────

    async def _get_daily_payload(
        self,
        force_refresh: bool = False,
        umo: str | None = None,
        need_summary: bool = False,
    ) -> tuple[dict[str, list[dict]], list[str], str, float]:
        today = date.today().strftime("%Y-%m-%d")
        all_sources = self._all_sources()
        enabled = self._enabled_sources()
        items_per_src = self._items_per_source()
        ai_filter = self._ai_only_filter()
        ttl_min = self._cache_ttl_minutes()
        cfg_hash = self._config_hash(enabled, items_per_src, ai_filter, all_sources)

        async with self._fetch_lock:
            now_ts = time.time()
            cached = None if (force_refresh or ttl_min == 0) else await self._read_cache()

            if cached:
                same_day = cached.get("date") == today
                same_cfg = cached.get("config_hash") == cfg_hash
                fetched_at = float(cached.get("fetched_at") or 0.0)
                not_expired = (now_ts - fetched_at) < ttl_min * 60
                news_data = cached.get("news_data") or {}
                total_items = sum(len(news_data.get(k, [])) for k in enabled)

                if same_day and same_cfg and not_expired and total_items > 0:
                    summary = str(cached.get("summary") or "")
                    failed_sources = list(cached.get("failed_sources") or [])
                    if need_summary and not summary:
                        summary = await self._generate_summary(news_data, enabled, all_sources, umo=umo)
                        if summary:
                            cached["summary"] = summary
                            await self._write_cache(cached)
                    logger.info(f"[AI日报] 命中缓存 {today}（{total_items} 条）")
                    return news_data, failed_sources, summary, fetched_at

            logger.info(f"[AI日报] 开始并发抓取 {len(enabled)} 个来源...")
            news_data, failed_sources = await fetch_all_news(
                source_keys=enabled,
                all_sources=all_sources,
                items_per_source=items_per_src,
                ai_only_filter=ai_filter,
                proxy=self._proxy(),
                verify_ssl=self._verify_ssl(),
            )
            total_items = sum(len(news_data.get(k, [])) for k in enabled)
            summary = ""
            if need_summary and total_items > 0:
                summary = await self._generate_summary(news_data, enabled, all_sources, umo=umo)

            fetched_at = time.time()
            if total_items > 0 and ttl_min > 0:
                await self._write_cache({
                    "date": today,
                    "config_hash": cfg_hash,
                    "fetched_at": fetched_at,
                    "news_data": news_data,
                    "failed_sources": failed_sources,
                    "summary": summary,
                })
                logger.info(f"[AI日报] 抓取完成并缓存（{total_items} 条，失败 {len(failed_sources)} 个源）")
            else:
                logger.warning(f"[AI日报] 本次抓取结果为空或禁用缓存（条数={total_items}），跳过写入缓存")

            return news_data, failed_sources, summary, fetched_at

    # ── 渲染与发送辅助 ─────────────────────────

    async def _render_card(self, render_data: dict) -> str:
        tmpl = get_html_template(self._card_theme())
        try:
            return await self.html_render(
                tmpl,
                render_data,
                options={"full_page": True, "type": "png"},
            )
        except TypeError:
            return await self.html_render(tmpl, render_data)

    async def _yield_news(
        self,
        event: AstrMessageEvent,
        news_data: dict[str, list[dict]],
        source_keys: list[str],
        all_sources: dict[str, dict],
        title: str = "AI 资讯日报",
        badge: str = "AI DAILY BRIEFING",
        summary: str = "",
        failed_sources: list[str] | None = None,
        force_text: bool = False,
    ):
        today = date.today().strftime("%Y-%m-%d")
        total = sum(len(news_data.get(k, [])) for k in source_keys)
        if total == 0:
            yield event.plain_result(
                "⚠️ 暂未获取到符合条件的 AI 资讯。\n"
                "可能原因：网络超时、来源暂不可用，或开启了代理但地址不可达。\n"
                "可使用 /ai日报来源 查看当前配置与状态。"
            )
            return

        failed_cnt = len(failed_sources or [])
        if not force_text and self._render_image():
            try:
                render_data = build_render_data(
                    news_data=news_data,
                    date_str=today,
                    source_keys=source_keys,
                    all_sources=all_sources,
                    summary=summary,
                    title=title,
                    badge=badge,
                    failed_count=failed_cnt,
                )
                img = await self._render_card(render_data)
                yield event.image_result(img)
                return
            except Exception as e:
                logger.warning(f"[AI日报] 图片渲染失败，自动降级为文字: {e}")

        yield event.plain_result(
            format_text(
                news_data=news_data,
                date_str=today,
                source_keys=source_keys,
                all_sources=all_sources,
                summary=summary,
                title=title,
                failed_count=failed_cnt,
            )
        )

    async def _build_push_chain(
        self,
        news_data: dict[str, list[dict]],
        source_keys: list[str],
        all_sources: dict[str, dict],
        summary: str,
        failed_sources: list[str],
    ) -> MessageChain:
        today = date.today().strftime("%Y-%m-%d")
        failed_cnt = len(failed_sources)
        if self._render_image():
            try:
                render_data = build_render_data(
                    news_data=news_data,
                    date_str=today,
                    source_keys=source_keys,
                    all_sources=all_sources,
                    summary=summary,
                    title="AI 资讯早报",
                    badge="DAILY PUSH",
                    failed_count=failed_cnt,
                )
                img = await self._render_card(render_data)
                img_str = str(img)
                comp = (
                    Comp.Image.fromURL(img_str)
                    if img_str.startswith(("http://", "https://"))
                    else Comp.Image.fromFileSystem(img_str)
                )
                return MessageChain(chain=[comp])
            except Exception as e:
                logger.warning(f"[AI日报] 定时推送图片渲染失败，降级为文字: {e}")

        text = format_text(
            news_data=news_data,
            date_str=today,
            source_keys=source_keys,
            all_sources=all_sources,
            summary=summary,
            title="AI 资讯早报",
            failed_count=failed_cnt,
        )
        return MessageChain(chain=[Comp.Plain(text)])

    # ── 定时推送后台循环 ───────────────────────

    async def _get_subscribers(self) -> list[str]:
        try:
            subs = await self.get_kv_data(_KV_SUBSCRIBERS_KEY, [])
            return [str(s) for s in subs] if isinstance(subs, list) else []
        except Exception:
            return []

    async def _scheduler_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(30)
                await self._check_and_push()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(f"[AI日报] 定时调度异常: {e}")

    async def _check_and_push(self) -> None:
        if not self._enable_schedule():
            return
        subscribers = await self._get_subscribers()
        if not subscribers:
            return

        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        last_push = await self.get_kv_data(_KV_LAST_PUSH_KEY, "")
        if last_push == today:
            return

        target_str = self._push_time()
        th, tm = map(int, target_str.split(":"))
        now_min = now.hour * 60 + now.minute
        target_min = th * 60 + tm
        # 仅在目标时间前后 2 分钟窗口内触发，避免重启时误触旧时段推送
        if not (0 <= (now_min - target_min) <= 2):
            return

        await self.put_kv_data(_KV_LAST_PUSH_KEY, today)
        logger.info(f"[AI日报] 触发每日定时推送（订阅会话数: {len(subscribers)}）")

        all_sources = self._all_sources()
        enabled = self._enabled_sources()
        news_data, failed_sources, summary, _ = await self._get_daily_payload(
            force_refresh=True,
            umo=subscribers[0],
            need_summary=self._ai_summary(),
        )
        total = sum(len(news_data.get(k, [])) for k in enabled)
        if total == 0:
            logger.warning("[AI日报] 定时推送抓取结果为空，本次取消发送")
            return

        chain = await self._build_push_chain(
            news_data=news_data,
            source_keys=enabled,
            all_sources=all_sources,
            summary=summary,
            failed_sources=failed_sources,
        )
        for umo in subscribers:
            try:
                await self.context.send_message(umo, chain)
                await asyncio.sleep(0.5)
            except Exception as e:
                logger.warning(f"[AI日报] 推送至 {umo} 失败: {e}")

    # ── 指令 ───────────────────────────────────

    @filter.command("ai日报")
    async def cmd_ai_daily(self, event: AstrMessageEvent):
        """获取今日 AI 日报"""
        self._ensure_scheduler_started()
        yield event.plain_result("⏳ 正在准备今日 AI 日报，请稍候...")
        try:
            all_sources = self._all_sources()
            enabled = self._enabled_sources()
            news_data, failed_sources, summary, _ = await self._get_daily_payload(
                force_refresh=False,
                umo=event.unified_msg_origin,
                need_summary=self._ai_summary(),
            )
            async for r in self._yield_news(
                event,
                news_data,
                enabled,
                all_sources,
                summary=summary,
                failed_sources=failed_sources,
            ):
                yield r
        except Exception as e:
            logger.error(f"[AI日报] 生成日报失败: {e}")
            yield event.plain_result(f"❌ 生成日报失败: {e}")

    @filter.command("ai日报刷新")
    async def cmd_ai_daily_refresh(self, event: AstrMessageEvent):
        """强制刷新今日 AI 日报（清除缓存重新抓取）"""
        yield event.plain_result("🔄 正在清除缓存并重新抓取最新 AI 资讯...")
        try:
            all_sources = self._all_sources()
            enabled = self._enabled_sources()
            news_data, failed_sources, summary, _ = await self._get_daily_payload(
                force_refresh=True,
                umo=event.unified_msg_origin,
                need_summary=self._ai_summary(),
            )
            async for r in self._yield_news(
                event,
                news_data,
                enabled,
                all_sources,
                summary=summary,
                failed_sources=failed_sources,
            ):
                yield r
        except Exception as e:
            logger.error(f"[AI日报] 刷新失败: {e}")
            yield event.plain_result(f"❌ 刷新失败: {e}")

    @filter.command("ai日报文字")
    async def cmd_ai_daily_text(self, event: AstrMessageEvent):
        """以纯文字（含完整链接）获取今日 AI 日报"""
        yield event.plain_result("⏳ 正在获取 AI 日报（文字版）...")
        try:
            all_sources = self._all_sources()
            enabled = self._enabled_sources()
            news_data, failed_sources, summary, _ = await self._get_daily_payload(
                force_refresh=False,
                umo=event.unified_msg_origin,
                need_summary=self._ai_summary(),
            )
            async for r in self._yield_news(
                event,
                news_data,
                enabled,
                all_sources,
                summary=summary,
                failed_sources=failed_sources,
                force_text=True,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 获取失败: {e}")

    @filter.command("ai日报来源")
    async def cmd_ai_daily_sources(self, event: AstrMessageEvent):
        """查看当前启用的新闻来源、缓存与定时状态"""
        all_sources = self._all_sources()
        enabled = self._enabled_sources()
        lines = ["📡 当前启用的 AI 新闻来源：\n"]
        for i, key in enumerate(enabled, 1):
            src = all_sources.get(key, {})
            region = src.get("region")
            tag = "🇨🇳" if region == "cn" else ("📌" if region == "custom" else "🌐")
            filt = " [AI过滤]" if (self._ai_only_filter() and src.get("ai_filter")) else ""
            lines.append(f"  {i}. {tag} {src.get('emoji', '')} {src.get('name', key)} (`{key}`){filt}")

        raw_cfg = self._cfg("enabled_sources", [])
        if isinstance(raw_cfg, list):
            removed = [s for s in raw_cfg if s in LEGACY_REMOVED_SOURCES]
            if removed:
                lines.append("\n⚠️ 以下旧版来源已下线（已自动跳过）：")
                for k in removed:
                    lines.append(f"  • {k}：{LEGACY_REMOVED_SOURCES[k]}")

        ttl = self._cache_ttl_minutes()
        cached = await self._read_cache()
        if cached and cached.get("date") == date.today().strftime("%Y-%m-%d"):
            age_min = max(0, int((time.time() - float(cached.get("fetched_at") or 0)) // 60))
            cache_status = f"今日已缓存（{age_min} 分钟前抓取，TTL {ttl} 分钟）"
        else:
            cache_status = f"暂无今日缓存（TTL {ttl} 分钟）"

        subs = await self._get_subscribers()
        is_sub = event.unified_msg_origin in subs
        sched_status = (
            f"已开启（每日 {self._push_time()}）"
            if self._enable_schedule()
            else "未开启（可在 WebUI 开启 enable_schedule）"
        )

        lines.append(f"\n⚙️ 主题: {self._card_theme()} | 每源: {self._items_per_source()} 条 | AI摘要: {'开' if self._ai_summary() else '关'}")
        lines.append(f"💾 缓存: {cache_status}")
        lines.append(f"⏰ 定时推送: {sched_status} | 本会话订阅: {'是' if is_sub else '否'}")
        yield event.plain_result("\n".join(lines))

    @filter.command("ai日报订阅")
    async def cmd_subscribe(self, event: AstrMessageEvent):
        """订阅每日定时 AI 日报推送"""
        self._ensure_scheduler_started()
        umo = event.unified_msg_origin
        subs = await self._get_subscribers()
        if umo in subs:
            msg = f"✅ 本会话已在每日 AI 日报订阅列表中（推送时间：{self._push_time()}）。"
        else:
            subs.append(umo)
            await self.put_kv_data(_KV_SUBSCRIBERS_KEY, subs)
            msg = f"✅ 已成功订阅每日 AI 日报（预计每日 {self._push_time()} 自动推送）。"

        if not self._enable_schedule():
            msg += "\n⚠️ 注意：当前插件配置中的 enable_schedule 尚未开启，请在 AstrBot WebUI 中启用后定时推送才会生效。"
        yield event.plain_result(msg)

    @filter.command("ai日报退订")
    async def cmd_unsubscribe(self, event: AstrMessageEvent):
        """退订每日定时 AI 日报推送"""
        umo = event.unified_msg_origin
        subs = await self._get_subscribers()
        if umo not in subs:
            yield event.plain_result("ℹ️ 本会话尚未订阅每日 AI 日报。")
            return
        subs = [s for s in subs if s != umo]
        await self.put_kv_data(_KV_SUBSCRIBERS_KEY, subs)
        yield event.plain_result("✅ 已取消本会话的每日 AI 日报定时推送。")

    @filter.command("ai搜")
    async def cmd_search(self, event: AstrMessageEvent, keyword: str = ""):
        """按关键词搜索今日 AI 资讯：/ai搜 <关键词>"""
        q = (keyword or "").strip()
        if not q:
            msg_str = (event.message_str or "").strip()
            parts = msg_str.split(maxsplit=1)
            if len(parts) > 1:
                q = parts[1].strip()
        if not q:
            yield event.plain_result("🔍 请提供搜索关键词，例如：/ai搜 DeepSeek 或 /ai搜 OpenAI")
            return

        yield event.plain_result(f"🔍 正在搜索与「{q}」相关的今日 AI 资讯...")
        try:
            all_sources = self._all_sources()
            enabled = self._enabled_sources()
            news_data, failed_sources, _, _ = await self._get_daily_payload(force_refresh=False)
            q_lower = q.lower()
            matched_data: dict[str, list[dict]] = {}
            matched_keys: list[str] = []

            for key in enabled:
                hits = [
                    item
                    for item in news_data.get(key, [])
                    if q_lower in item.get("title", "").lower()
                    or q_lower in item.get("summary", "").lower()
                ]
                if hits:
                    matched_data[key] = hits
                    matched_keys.append(key)

            if not matched_keys:
                yield event.plain_result(
                    f"😔 今日已启用来源中暂未找到包含「{q}」的资讯。\n"
                    "可尝试换个关键词，或先发送 /ai日报刷新 获取最新数据。"
                )
                return

            async for r in self._yield_news(
                event,
                matched_data,
                matched_keys,
                all_sources,
                title=f"AI 资讯搜索：{q}",
                badge="KEYWORD SEARCH",
                failed_sources=failed_sources,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 搜索失败: {e}")

    @filter.command("ai源")
    async def cmd_source(self, event: AstrMessageEvent, query: str = ""):
        """查询单个新闻源最新资讯：/ai源 <名称或key>"""
        q = (query or "").strip()
        if not q:
            yield event.plain_result("📡 请指定来源名称或 key，例如：/ai源 新智元、/ai源 infoq_cn、/ai源 openai")
            return

        all_sources = self._all_sources()
        key = resolve_source_key(q, all_sources)
        if not key:
            if q.lower() in LEGACY_REMOVED_SOURCES:
                yield event.plain_result(f"⚠️ 来源 {q} 已下线：{LEGACY_REMOVED_SOURCES[q.lower()]}")
            else:
                yield event.plain_result(f"❌ 未找到匹配来源「{q}」，请使用 /ai日报来源 或 /ai日报帮助 查看可用 key。")
            return

        src = all_sources[key]
        yield event.plain_result(f"⏳ 正在获取 {src['emoji']} {src['name']} 最新资讯...")
        try:
            news_data, failed = await fetch_all_news(
                source_keys=[key],
                all_sources=all_sources,
                items_per_source=8,
                ai_only_filter=self._ai_only_filter(),
                proxy=self._proxy(),
                verify_ssl=self._verify_ssl(),
            )
            async for r in self._yield_news(
                event,
                news_data,
                [key],
                all_sources,
                title=f"{src['name']} · AI 速递",
                badge="SINGLE SOURCE",
                failed_sources=failed,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 获取失败: {e}")

    @filter.command("ai新闻")
    async def cmd_ai_news_quick(self, event: AstrMessageEvent):
        """快速获取精选 AI 快讯（量子位+新智元+InfoQ，每源 2 条）"""
        yield event.plain_result("⏳ 正在抓取精选 AI 快讯...")
        try:
            quick_sources = ["qbitai", "aiera", "infoq_cn"]
            news_data, failed = await fetch_all_news(
                source_keys=quick_sources,
                all_sources=NEWS_SOURCES,
                items_per_source=2,
                ai_only_filter=self._ai_only_filter(),
                proxy=self._proxy(),
                verify_ssl=self._verify_ssl(),
            )
            async for r in self._yield_news(
                event,
                news_data,
                quick_sources,
                NEWS_SOURCES,
                title="AI 精选快讯",
                badge="QUICK BRIEF",
                failed_sources=failed,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 获取失败: {e}")

    @filter.command("量子位")
    async def cmd_qbitai(self, event: AstrMessageEvent):
        """获取量子位最新 AI 资讯"""
        yield event.plain_result("⏳ 正在获取量子位最新资讯...")
        try:
            news_data, failed = await fetch_all_news(
                ["qbitai"],
                NEWS_SOURCES,
                items_per_source=8,
                proxy=self._proxy(),
                verify_ssl=self._verify_ssl(),
            )
            async for r in self._yield_news(
                event, news_data, ["qbitai"], NEWS_SOURCES,
                title="量子位 · 最新资讯", badge="QBITAI", failed_sources=failed,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 获取失败: {e}")

    @filter.command("新智元")
    async def cmd_aiera(self, event: AstrMessageEvent):
        """获取新智元最新 AI 资讯"""
        yield event.plain_result("⏳ 正在获取新智元最新资讯...")
        try:
            news_data, failed = await fetch_all_news(
                ["aiera"],
                NEWS_SOURCES,
                items_per_source=8,
                proxy=self._proxy(),
                verify_ssl=self._verify_ssl(),
            )
            async for r in self._yield_news(
                event, news_data, ["aiera"], NEWS_SOURCES,
                title="新智元 · 最新资讯", badge="AI ERA", failed_sources=failed,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 获取失败: {e}")

    @filter.command("机器之心")
    async def cmd_jiqizhixin(self, event: AstrMessageEvent):
        """机器之心 RSS 变更说明"""
        yield event.plain_result(
            "ℹ️ 机器之心官方公开 RSS 接口已关闭（现仅返回数据服务说明页）。\n"
            "• 可改用 /新智元 或 /量子位 获取同类中文 AI 深度资讯\n"
            "• 若您有自建 RSSHub，可在 WebUI 的 custom_sources 中添加并继续使用"
        )

    @filter.command("hn今日ai")
    async def cmd_hn_ai_today(self, event: AstrMessageEvent):
        """获取 Hacker News AI 精选热帖"""
        yield event.plain_result("⏳ 正在获取 Hacker News AI 热帖...")
        try:
            news_data, failed = await fetch_all_news(
                ["hacker_news"],
                NEWS_SOURCES,
                items_per_source=8,
                proxy=self._proxy(),
                verify_ssl=self._verify_ssl(),
            )
            async for r in self._yield_news(
                event, news_data, ["hacker_news"], NEWS_SOURCES,
                title="Hacker News · AI 精选", badge="HACKER NEWS", failed_sources=failed,
            ):
                yield r
        except Exception as e:
            yield event.plain_result(f"❌ 获取失败: {e}")

    @filter.command("ai日报帮助")
    async def cmd_help(self, event: AstrMessageEvent):
        """显示 AI 日报插件 v3.0 帮助"""
        help_text = (
            "📰 AI 日报插件 v3.0 · 指令指南\n\n"
            "【核心指令】\n"
            "/ai日报         - 获取今日 AI 日报（图片卡片 / 文字）\n"
            "/ai日报文字     - 获取带完整链接的纯文字日报\n"
            "/ai日报刷新     - 强制清除缓存并重新抓取\n"
            "/ai日报来源     - 查看启用来源、缓存与定时状态\n"
            "/ai日报订阅     - 订阅每日定时推送\n"
            "/ai日报退订     - 取消每日定时推送\n"
            "/ai日报帮助     - 显示本帮助\n\n"
            "【检索与单源速递】\n"
            "/ai搜 <关键词>  - 搜索今日新闻（如 /ai搜 DeepSeek）\n"
            "/ai源 <名称>    - 查看指定来源（如 /ai源 新智元）\n"
            "/ai新闻         - 精选快讯（量子位+新智元+InfoQ）\n"
            "/量子位         - 量子位最新 8 条资讯\n"
            "/新智元         - 新智元最新 8 条资讯\n"
            "/hn今日ai       - Hacker News AI 高分热帖\n\n"
            "【🇨🇳 大陆默认来源（7个，均已实测可用）】\n"
            "⚛️ 量子位(qbitai) | 🧬 新智元(aiera) | 📊 InfoQ(infoq_cn)\n"
            "⚡ 雷峰网(leiphone) | 💡 爱范儿(ifanr) | 🖥️ IT之家(ithome) | 🔭 钛媒体(tmtpost)\n"
            "另可选：oschina, solidot, sspai, v2ex_tech\n\n"
            "【🌐 国际来源（支持代理）】\n"
            "hacker_news, arxiv_ai, the_verge_ai, techcrunch_ai,\n"
            "openai_blog, google_ai, deepmind, hugging_face_blog,\n"
            "mit_tech_review, marktechpost, simonwillison, import_ai\n\n"
            "💡 支持在 WebUI 配置 custom_sources 添加自定义 RSS（格式：名称|URL|ai）"
        )
        yield event.plain_result(help_text)

    # ── LLM Tool ──────────────────────────────

    @filter.llm_tool(name="get_ai_news")
    async def tool_get_ai_news(
        self,
        event: AstrMessageEvent,
        source: str = "",
        keyword: str = "",
        force_refresh: bool = False,
    ) -> str:
        """获取今日最新的 AI 人工智能领域资讯新闻，支持按来源或关键词筛选。

        Args:
            source (string): 可选，指定新闻来源名称或 key（如 qbitai、新智元、hacker_news、openai_blog），留空则汇总全部已启用来源
            keyword (string): 可选，按关键词过滤新闻标题或摘要（如 DeepSeek、OpenAI、Agent）
            force_refresh (boolean): 是否忽略缓存强制重新抓取，默认 false
        """
        try:
            today = date.today().strftime("%Y-%m-%d")
            all_sources = self._all_sources()

            if source and source.strip():
                key = resolve_source_key(source.strip(), all_sources)
                if not key:
                    return f"未找到名为「{source}」的新闻来源。"
                news_data, _ = await fetch_all_news(
                    source_keys=[key],
                    all_sources=all_sources,
                    items_per_source=8,
                    ai_only_filter=self._ai_only_filter(),
                    proxy=self._proxy(),
                    verify_ssl=self._verify_ssl(),
                )
                target_keys = [key]
            else:
                news_data, _, _, _ = await self._get_daily_payload(force_refresh=bool(force_refresh))
                target_keys = self._enabled_sources()

            if keyword and keyword.strip():
                kw = keyword.strip().lower()
                filtered: dict[str, list[dict]] = {}
                filtered_keys: list[str] = []
                for k in target_keys:
                    hits = [
                        it
                        for it in news_data.get(k, [])
                        if kw in it.get("title", "").lower() or kw in it.get("summary", "").lower()
                    ]
                    if hits:
                        filtered[k] = hits
                        filtered_keys.append(k)
                return format_for_llm(filtered, today, filtered_keys, all_sources)

            return format_for_llm(news_data, today, target_keys, all_sources)
        except Exception as e:
            return f"获取 AI 新闻失败: {e}"
