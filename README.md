# DailyStore

[UtopiaDaily](https://github.com/UtopiaXC/UtopiaDaily) 的第三方扩展与主题商店仓库（由 SaltyFish 维护）。

遵循官方协议与开发规范：
- [Store Protocol](https://github.com/UtopiaXC/UtopiaDaily/blob/main/assets/docs/STORE_PROTOCOL.md)
- [Plugin & Theme Specification](https://github.com/UtopiaXC/UtopiaDaily/blob/main/assets/docs/PLUGIN_AND_THEME_SPEC.md)

## 在 UtopiaDaily 中订阅本仓库

在 UtopiaDaily 管理后台的 **Extension Store** 中添加以下任一索引地址：

- **Release 模式（推荐）**：
  `https://github.com/SaltyFishBackup/DailyStore/releases/latest/download/store.json`
- **Raw 分支模式**：
  `https://raw.githubusercontent.com/SaltyFishBackup/DailyStore/main/store.json`

## 目录结构

```text
DailyStore/
├── store.json                  # 商店索引清单 (schema_version: 1)
├── scripts/
│   └── build_index.py          # 打包扩展并生成 store.json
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

生成用于 GitHub Releases 的压缩包与索引到 `dist/`：

```bash
python scripts/build_index.py --mode release
```

或直接生成 `packages/` 与根目录 `store.json`（用于 Raw 分支模式）：

```bash
python scripts/build_index.py --mode raw
```

推送 `v*` 标签或手动触发 `Publish Extension Store` GitHub Actions 工作流即可自动构建并发布 Release 资产。

## License

[MIT](./LICENSE) © 2026 SaltyFish
