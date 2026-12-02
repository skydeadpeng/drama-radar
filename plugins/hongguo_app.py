"""面向红果短剧客户端的精简聚合数据插件。

1. 分析器 `app_radar`：把潜力新剧、各类飙升榜、热门升温题材、今日要点与 4 大官榜趋势角标
   连同剧集目录里的永久封面和短简介，打包成单一轻量 JSON（_site/data/<source>/app_radar.json）。
2. 报告器 `app_feed`：同步落盘到仓库 `data/app-radar.json`（字段确定性输出，无额外时间戳抖动），
   方便客户端通过 raw.githubusercontent.com + 国内镜像/jsDelivr 稳定拉取。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from radar.analysis.util import fmt_count
from radar.core.registry import ANALYZERS, REPORTERS
from radar.core.store import write_json

DEFAULT_DASHBOARD_URL = "https://skydeadpeng.github.io/drama-radar/"
DEFAULT_TOP_N = 40
_LIST_ORDER = ("potential", "fav", "rank_up", "heat_rate", "new_entries", "fav_7d")
_SHRINK_IMAGE_RE = re.compile(r"~tplv-shrink:[^/]+\.image$", re.IGNORECASE)


def normalize_cover(url: Optional[str]) -> str:
    """规范化公开封面地址：仅允许 https，并将 ByteCDN .image 转为 WebView 通用的 .webp。"""
    if not isinstance(url, str):
        return ""
    clean = url.strip()
    if clean.startswith("http://"):
        clean = "https://" + clean[7:]
    if not clean.startswith("https://") or len(clean) > 2048 or any(ch.isspace() for ch in clean):
        return ""
    if _SHRINK_IMAGE_RE.search(clean):
        return clean[:-6] + ".webp"
    return clean


def _short_desc(text: Optional[str], limit: int = 120) -> str:
    if not isinstance(text, str):
        return ""
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _format_heat(value: Optional[int]) -> str:
    if value is None or value <= 0:
        return ""
    return fmt_count(value)


_SHORT_BOARD_NAMES = {
    "热播榜": "热播",
    "真人剧热播榜": "真人",
    "漫剧热播榜": "漫剧",
    "AI剧热播榜": "AI",
}


def _short_board(board_label: Optional[str]) -> str:
    if not board_label:
        return ""
    return _SHORT_BOARD_NAMES.get(board_label, board_label.replace("热播榜", "").strip() or board_label)


def _metric_label(list_key: str, item: Dict[str, Any]) -> str:
    if list_key == "potential":
        score = item.get("score")
        return f"潜力 {score:.0f}" if isinstance(score, (int, float)) else "潜力新剧"
    if list_key == "fav":
        return f"收藏 {fmt_count(item.get('value'), signed=True)}" if item.get("value") is not None else ""
    if list_key == "fav_7d":
        return f"7日收藏 {fmt_count(item.get('value'), signed=True)}" if item.get("value") is not None else ""
    if list_key == "rank_up":
        val = item.get("value")
        short_board = _short_board(item.get("board_label"))
        if isinstance(val, (int, float)) and val > 0:
            return f"{short_board} ↑{int(val)}".strip()
        return ""
    if list_key == "heat_rate":
        val = item.get("value")
        return f"热度 {val:+.1%}" if isinstance(val, (int, float)) else ""
    if list_key == "new_entries":
        rank = item.get("rank") or item.get("value")
        short_board = _short_board(item.get("board_label"))
        if isinstance(rank, (int, float)) and rank > 0:
            return f"NEW {short_board}#{int(rank)}".strip()
        return "首次上榜"
    return ""


def _enrich_item(
    list_key: str,
    raw: Dict[str, Any],
    rank_index: int,
    catalog: Dict[str, Dict[str, Any]],
    drama_metrics: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    sid = str(raw.get("id") or "").strip()
    title = str(raw.get("title") or "").strip()
    if not sid.isdigit() or not title:
        return None
    cat = catalog.get(sid) or {}
    dm = drama_metrics.get(sid) or {}
    cover = normalize_cover(cat.get("cover"))
    episodes = raw.get("episodes") or dm.get("episodes") or cat.get("episodes") or 0
    heat = raw.get("heat") if raw.get("heat") is not None else dm.get("heat")
    tags = [str(t) for t in (raw.get("tags") or dm.get("tags") or []) if t][:3]

    entry: Dict[str, Any] = {
        "series_id": sid,
        "title": title,
        "cover": cover,
        "rank": rank_index,
        "episodes": int(episodes) if isinstance(episodes, (int, float)) and episodes > 0 else 0,
        "tags": tags,
        "heat": int(heat) if isinstance(heat, (int, float)) and heat > 0 else 0,
        "heat_text": _format_heat(heat) if isinstance(heat, (int, float)) and heat > 0 else "",
        "metric": _metric_label(list_key, raw),
    }
    if raw.get("rating") is not None:
        entry["rating"] = round(float(raw["rating"]), 1)
    elif dm.get("rating") is not None:
        entry["rating"] = round(float(dm["rating"]), 1)
    if raw.get("age_days") is not None:
        entry["age_days"] = int(raw["age_days"])
    if raw.get("is_new") or dm.get("is_new"):
        entry["is_new"] = True
    if raw.get("score") is not None:
        entry["score"] = round(float(raw["score"]), 1)
    if raw.get("reasons"):
        entry["reasons"] = [str(r) for r in raw["reasons"][:2] if r]
    if raw.get("d_fav") is not None:
        entry["d_fav"] = int(raw["d_fav"])
    elif dm.get("d_fav") is not None:
        entry["d_fav"] = int(dm["d_fav"])
    if raw.get("board"):
        entry["board"] = str(raw["board"])
    if raw.get("board_label"):
        entry["board_label"] = str(raw["board_label"])
    if raw.get("kind") or dm.get("kind"):
        entry["kind"] = str(raw.get("kind") or dm.get("kind"))
    desc = _short_desc(cat.get("synopsis"))
    if desc:
        entry["description"] = desc
    return entry


@ANALYZERS.register(
    "app_radar",
    depends=["metrics", "boards", "movers", "potential", "tags", "insights"],
    order=95,
)
def app_radar(ctx) -> Dict[str, Any]:
    settings = ctx.config.reporters.get("app_feed") or {}
    top_n = max(10, min(60, int(settings.get("top_n", DEFAULT_TOP_N))))
    dashboard_url = str(settings.get("dashboard_url") or DEFAULT_DASHBOARD_URL).strip()

    metrics = ctx.results["metrics"]
    boards = ctx.results["boards"]
    movers = ctx.results["movers"]
    potential = ctx.results["potential"]
    tags = ctx.results["tags"]
    insights = ctx.results["insights"]
    catalog = ctx.history.catalog or {}
    drama_metrics = metrics.get("dramas") or {}
    latest_snap = ctx.history.latest or {}

    # 1. 精选 6 组趋势榜单（带封面、短简介、核心指标与推荐理由）
    lists: Dict[str, List[Dict[str, Any]]] = {}
    potential_rows = potential.get("items") or []
    lists["potential"] = [
        row
        for idx, raw in enumerate(potential_rows[:top_n], 1)
        if (row := _enrich_item("potential", raw, idx, catalog, drama_metrics)) is not None
    ]
    mover_lists = movers.get("lists") or {}
    for key in _LIST_ORDER[1:]:
        raw_items = (mover_lists.get(key) or {}).get("items") or []
        lists[key] = [
            row
            for idx, raw in enumerate(raw_items[:top_n], 1)
            if (row := _enrich_item(key, raw, idx, catalog, drama_metrics)) is not None
        ]

    # 2. 4 大官榜趋势角标映射（供红果现有热播榜直接叠加 NEW / 回榜 / ↑N / 评分 / 收藏日增）
    potential_scores = {str(x.get("id")): round(float(x["score"]), 1) for x in potential_rows if x.get("id") and x.get("score") is not None}
    board_trends: Dict[str, Dict[str, Any]] = {}
    for board_key, board_data in (boards.get("boards") or {}).items():
        for row in board_data.get("rows") or []:
            sid = str(row.get("id") or "").strip()
            if not sid.isdigit():
                continue
            target = board_trends.setdefault(sid, {"boards": {}})
            b_info: Dict[str, Any] = {"r": int(row["rank"])}
            if row.get("delta") is not None and row["delta"] != 0:
                b_info["d"] = int(row["delta"])
            if row.get("badge"):
                b_info["b"] = str(row["badge"])
            if row.get("streak") and int(row["streak"]) > 1:
                b_info["st"] = int(row["streak"])
            target["boards"][board_key] = b_info
            if row.get("rating") is not None and "rating" not in target:
                target["rating"] = round(float(row["rating"]), 1)
            if row.get("d_fav") is not None and "d_fav" not in target:
                target["d_fav"] = int(row["d_fav"])
            if row.get("is_new"):
                target["is_new"] = True
            if sid in potential_scores and "score" not in target:
                target["score"] = potential_scores[sid]

    # 3. 升温最快的题材（热播榜 Top 8）
    hot_tags_data = (tags.get("boards") or {}).get("hot") or {}
    rising_source = hot_tags_data.get("rising") or hot_tags_data.get("tags") or []
    rising_tags = []
    for item in rising_source[:8]:
        tag = str(item.get("tag") or "").strip()
        if not tag:
            continue
        row_tag: Dict[str, Any] = {
            "tag": tag,
            "count": int(item.get("count") or 0),
            "heat_share": round(float(item.get("heat_share") or 0), 4),
        }
        if item.get("momentum") is not None:
            row_tag["momentum"] = round(float(item["momentum"]), 2)
        rising_tags.append(row_tag)

    # 4. 今日要点（精简前 6 条）
    brief_insights = []
    for item in (insights.get("items") or [])[:6]:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        entry_ins: Dict[str, Any] = {"kind": str(item.get("kind") or ""), "text": text}
        if item.get("id"):
            entry_ins["series_id"] = str(item["id"])
        brief_insights.append(entry_ins)

    return {
        "schema": 1,
        "source": ctx.source.id,
        "date": metrics.get("date") or "",
        "prev_date": metrics.get("prev_date") or "",
        "fetched_at": latest_snap.get("fetched_at") or "",
        "history_days": len(ctx.history.dates),
        "dashboard_url": dashboard_url,
        "insights": brief_insights,
        "rising_tags": rising_tags,
        "lists": lists,
        "board_trends": board_trends,
    }


@REPORTERS.register("app_feed")
def app_feed_reporter(ctx, settings: Dict[str, Any]) -> List[Path]:
    """把红果客户端精简聚合 JSON 同步写入仓库 data/app-radar.json。"""
    if ctx.source.id != "hongguo":
        return []
    payload = ctx.results.get("app_radar")
    if not payload:
        return []
    out_path = ctx.config.paths.data / "app-radar.json"
    write_json(out_path, payload, compact=True, sort_keys=True)
    return [out_path]
