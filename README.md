# DailyStore

[UtopiaDaily](https://github.com/UtopiaXC/UtopiaDaily) 的第三方扩展与主题商店仓库（由 SaltyFish 维护）。

遵循官方协议与开发规范：
- [Store Protocol](https://github.com/UtopiaXC/UtopiaDaily/blob/main/assets/docs/STORE_PROTOCOL.md)
- [Plugin & Theme Specification](https://github.com/UtopiaXC/UtopiaDaily/blob/main/assets/docs/PLUGIN_AND_THEME_SPEC.md)

## 三个商店订阅源（FULL / NORMAL / R18）

本仓库提供三个独立的商店索引文件，可在 UtopiaDaily 管理后台的 **Extension Store** 中按需订阅：

| 分级 | 说明 | Raw 分支地址 | Release 地址 |
| :--- | :--- | :--- | :--- |
| **FULL** | 全部扩展与主题（含普通与 R18） | `https://raw.githubusercontent.com/SaltyFishBackup/DailyStore/main/store_full.json` | `https://github.com/SaltyFishBackup/DailyStore/releases/latest/download/store_full.json` |
| **NORMAL** | 仅全年龄 / 普通新闻与内容扩展 | `https://raw.githubusercontent.com/SaltyFishBackup/DailyStore/main/store_normal.json` | `https://github.com/SaltyFishBackup/DailyStore/releases/latest/download/store_normal.json` |
| **R18** | 仅包含色情限制级（R18）内容扩展 | `https://raw.githubusercontent.com/SaltyFishBackup/DailyStore/main/store_r18.json` | `https://github.com/SaltyFishBackup/DailyStore/releases/latest/download/store_r18.json` |

## 收录插件

### 全年龄新闻与热榜 (`NORMAL`)
- `bbc_chinese` — BBC 中文网（简体）
- `nytimes_chinese` — 纽约时报中文网
- `yahoo_news_jp` — Yahoo!ニュース（雅虎日本新闻）
- `weibo_hot` — 新浪微博热搜榜
- `sina_news` — 新浪新闻
- `toutiao_hot` — 今日头条热榜
- `netease_news` — 网易新闻

### 限制级 (`R18`)
- `javdb` — JavDB 影片信息与标签抓取（支持 HTTP/HTTPS 代理，直接输出抓取标签并内置 Taxonomy）
- `hanime1` — Hanime1.me 动画信息与标签抓取（支持 HTTP/HTTPS 代理与可选 Cookie/User-Agent）

## 目录结构

```text
DailyStore/
├── store_full.json             # 全部商店索引 (schema_version: 1)
├── store_normal.json           # 普通商店索引 (schema_version: 1)
├── store_r18.json              # R18 商店索引 (schema_version: 1)
├── packages/                   # Raw 模式打包后的扩展归档
├── scripts/
│   └── build_index.py          # 打包扩展并生成三个商店索引
├── scrapers/                   # 抓取插件 (kind: scraper)
├── push/                       # 推送插件 (kind: push)
├── themes/
│   ├── newspaper/              # 报纸前端主题 (kind: newspaper_theme)
│   └── push/                   # 推送模板主题 (kind: push_theme)
└── .github/
    └── workflows/
        └── release-store.yml   # 自动打包并发布到 GitHub Releases
```

## 本地构建与发布

生成 `packages/` 与根目录 `store_full.json` / `store_normal.json` / `store_r18.json`（用于 Raw 分支模式）：

```bash
python scripts/build_index.py --mode raw
```

生成用于 GitHub Releases 的压缩包与索引到 `dist/`：

```bash
python scripts/build_index.py --mode release
```

## License

[MIT](./LICENSE) © 2026 SaltyFish
