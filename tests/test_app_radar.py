"""红果客户端精简聚合插件（plugins.hongguo_app）单元测试。"""

from __future__ import annotations

import json
import shutil
import unittest

from plugins.hongguo_app import normalize_cover
from radar.core.registry import ANALYZERS, REPORTERS, load_plugins
from radar.core.store import Store
from radar.site import build_site
from tests.helpers import snapshot, temp_config


class AppRadarPluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        load_plugins(["plugins.hongguo_app"])

    def test_plugin_registered(self) -> None:
        self.assertIn("app_radar", [e.name for e in ANALYZERS.entries()])
        self.assertIn("app_feed", [e.name for e in REPORTERS.entries()])

    def test_normalize_cover(self) -> None:
        self.assertEqual(
            normalize_cover("https://p3-novel.byteimg.com/novel-pic/abc~tplv-shrink:640:0.image"),
            "https://p3-novel.byteimg.com/novel-pic/abc~tplv-shrink:640:0.webp",
        )
        self.assertEqual(
            normalize_cover("http://p6-novel.byteimg.com/novel-pic/abc~tplv-shrink:640:0.image"),
            "https://p6-novel.byteimg.com/novel-pic/abc~tplv-shrink:640:0.webp",
        )
        self.assertEqual(normalize_cover("javascript:alert(1)"), "")
        self.assertEqual(normalize_cover(None), "")

    def test_build_and_reporter_output(self) -> None:
        cfg = temp_config(
            {
                "general": {"plugins": ["plugins.hongguo_app"]},
                "sources": {"hongguo": {"enabled": True, "boards": ["hot", "real"]}},
                "reporters": {
                    "markdown": {"enabled": False},
                    "app_feed": {
                        "enabled": True,
                        "dashboard_url": "https://skydeadpeng.github.io/drama-radar/",
                        "top_n": 20,
                    },
                },
            }
        )
        try:
            store = Store(cfg.paths, "hongguo")
            store.save(
                snapshot(
                    "2026-12-01",
                    boards={
                        "hot": [("10001", 60000000), ("10002", 50000000)],
                        "real": [("10002", 50000000)],
                    },
                    items={
                        "10001": {"title": "老剧甲", "tags": ["都市", "逆袭"], "heat": 60000000, "fav": 100000, "rating": 8.5, "first_visible": "2026-11-01", "episodes": 80},
                        "10002": {"title": "新剧乙", "tags": ["玄幻", "系统"], "heat": 50000000, "fav": 200000, "rating": 9.1, "first_visible": "2026-11-29", "episodes": 60},
                    },
                )
            )
            store.save(
                snapshot(
                    "2026-12-02",
                    boards={
                        "hot": [("10002", 58000000), ("10003", 55000000), ("10001", 54000000)],
                        "real": [("10002", 58000000)],
                    },
                    items={
                        "10001": {"title": "老剧甲", "tags": ["都市", "逆袭"], "heat": 54000000, "fav": 110000, "rating": 8.5, "first_visible": "2026-11-01", "episodes": 80},
                        "10002": {"title": "新剧乙", "tags": ["玄幻", "系统"], "heat": 58000000, "fav": 450000, "rating": 9.2, "first_visible": "2026-11-29", "episodes": 60},
                        "10003": {"title": "新上榜丙", "tags": ["穿越", "奇幻"], "heat": 55000000, "fav": 180000, "rating": 8.9, "first_visible": "2026-12-01", "episodes": 72},
                    },
                )
            )
            store.save_catalog(
                {
                    "10002": {
                        "title": "新剧乙",
                        "cover": "https://p3-novel.byteimg.com/novel-pic/test~tplv-shrink:640:0.image",
                        "synopsis": "这是一段简介。",
                        "episodes": 60,
                    }
                }
            )

            out = cfg.paths.root / "_site"
            build_site(cfg, out, ["hongguo"], log=lambda _msg: None)

            site_json = out / "data" / "hongguo" / "app_radar.json"
            repo_json = cfg.paths.data / "app-radar.json"
            self.assertTrue(site_json.exists())
            self.assertTrue(repo_json.exists())

            payload = json.loads(repo_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], 1)
            self.assertEqual(payload["date"], "2026-12-02")
            self.assertEqual(payload["dashboard_url"], "https://skydeadpeng.github.io/drama-radar/")
            self.assertIn("potential", payload["lists"])
            self.assertIn("fav", payload["lists"])
            self.assertIn("rank_up", payload["lists"])
            self.assertIn("10002", payload["board_trends"])
            self.assertEqual(payload["board_trends"]["10002"]["boards"]["hot"]["d"], 1)
            self.assertEqual(payload["board_trends"]["10003"]["boards"]["hot"]["b"], "new")

            pot_10002 = next(x for x in payload["lists"]["potential"] if x["series_id"] == "10002")
            self.assertEqual(pot_10002["cover"], "https://p3-novel.byteimg.com/novel-pic/test~tplv-shrink:640:0.webp")
            self.assertEqual(pot_10002["episodes"], 60)
            self.assertTrue(pot_10002["metric"].startswith("潜力"))
        finally:
            shutil.rmtree(cfg.paths.root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
