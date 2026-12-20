# Node Geo Tester

v2rayN / Clash Verge 分组节点批量出口地理位置测试工具。

## 功能

- 读取 v2rayN 的 `guiConfigs/guiNDB.db`，按分组取出节点，启动临时 xray / sing-box 本地 SOCKS 代理逐个测试，这个就在你`下的软件位置的目录`
- 读取 Clash Verge 的 `profiles.yaml`（或单个 YAML 配置），启动临时 mihomo 本地代理逐个测试，这个一般在`%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\`
- 通过代理访问 Cloudflare trace、ip-api、BrowserLeaks，读取出口 IP 与国家/城市（各检测源可单独开关）
- 可选 fast.com 下载测速
- 结果表格显示，支持中英双语即时切换与导出 CSV

## 依赖

```bash
pip install requests[socks] pyyaml
pip install curl_cffi   # 可选；BrowserLeaks 有 Cloudflare 防护时强烈建议安装
```

## 使用

```bash
python geo_tester.py
```

在界面里选择 v2rayN 目录或 Clash 配置，读取分组后开始测试。需要本机有 xray / sing-box / mihomo 可执行文件（v2rayN、Clash Verge 自带，界面里填路径）。

Windows 用户可直接下载 Release 里的 `NodeGeoTester.exe`，免装 Python。把uninstall.exe放在同一目录，执行后就卸载。

## 说明

- 节点凭证只在本地读取、只在本机启动临时代理，不上传任何服务器
- 测试结果有 24 小时本地缓存，可强制重测
