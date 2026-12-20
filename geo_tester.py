#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v2rayN / Clash Verge 分组节点批量出口地理位置测试工具

原理：
  1. v2rayN 模式：读取 guiConfigs/guiNDB.db，按分组取出节点，启动临时 xray / sing-box 本地 SOCKS 代理
  2. Clash Verge 模式：读取 profiles.yaml（或单个 YAML 配置），按订阅/配置取出节点，启动临时 mihomo 本地代理
  3. 通过该代理访问 Cloudflare trace（出口IP+机房）、ip-api、browserleaks.com/ip（均可单独开关），
     读取出口 IP 与国家/城市，可选执行 fast.com 下载测速
  4. 结果显示在表格中，支持双语即时切换与导出 CSV

依赖：
  pip install requests[socks] pyyaml
  pip install curl_cffi        # 可选；BrowserLeaks 有 Cloudflare 防护时强烈建议安装
"""
import csv
import glob
import html as htmlmod
import json
import os
import queue
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog, messagebox, ttk

import requests

try:
    import yaml  # type: ignore
except Exception:  # noqa
    yaml = None

try:
    from curl_cffi import requests as cffi_requests  # type: ignore
except Exception:  # noqa
    cffi_requests = None

CONFIG_TYPE = {1: "vmess", 3: "shadowsocks", 5: "vless", 6: "trojan"}
UA_BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
IS_WIN = sys.platform.startswith("win")
SINGBOX_TYPES = {7: "hysteria2", 8: "tuic", 9: "wireguard"}

BASE_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
CONFIG_FILE = os.path.join(BASE_DIR, "v2rayn_geo_tester_config.json")
CACHE_FILE = os.path.join(BASE_DIR, "v2rayn_geo_tester_cache.json")
CACHE_TTL = 24 * 3600


# --------------------------------------------------------------------------
# 多语言字典（所有界面与状态文案集中在此）
# --------------------------------------------------------------------------
I18N = {
    "zh": {
        "win_title": "v2rayN / Clash Verge 分组节点出口地理位置批量测试",
        "lang_btn": "English",
        "client_mode": "客户端",
        "v2rayn_dir": "v2rayN 目录",
        "clash_dir": "Clash 配置",
        "browse": "浏览",
        "browse_yaml": "选YAML",
        "load_groups": "读取分组",
        "xray_path": "xray 路径",
        "singbox_path": "sing-box 路径",
        "mihomo_path": "mihomo 路径",
        "group": "分组",
        "concurrency": "并发",
        "timeout": "超时(秒)",
        "save_debug": "保存原始响应到 ./debug",
        "speed_test": "fast.com 速度测试",
        "per_node": "每节点",
        "sec": "秒",
        "auto_sort": "完成后自动排序",
        "sources": "检测源",
        "force_retest": "强制重测（忽略24小时缓存）",
        "start": "开始测试",
        "stop": "停止",
        "sort_btn": "按国家+速度排序",
        "export_btn": "导出CSV",
        "col_idx": "#",
        "col_name": "节点备注",
        "col_addr": "节点地址",
        "col_exit_ip": "出口IP",
        "col_ipapi": "ip-api 位置 | ISP | CF机房",
        "col_bl_country": "BrowserLeaks 国家",
        "col_bl_city": "BrowserLeaks 城市",
        "col_speed": "速度(Mbps)",
        "col_status": "状态",
        "ungrouped": "（未分组）",
        "info_init_v2rayn": "请选择 v2rayN 目录（含 guiConfigs 文件夹）后点击“读取分组”",
        "info_init_clash": "请选择 Clash Verge 数据目录或 YAML 配置文件后点击“读取分组”",
        "info_copied_tip": "已复制全部提示内容到剪贴板",
        "info_copied_row": "已复制该行全部内容到剪贴板",
        "info_loaded_v2": "已读取 {n} 个分组，数据库：{path}",
        "info_loaded_clash": "已读取 {n} 个配置分组，来源：{path}",
        "info_stopping": "正在停止……",
        "info_progress": "进度 {done}/{total}",
        "info_done": "完成：{done}/{total}",
        "dlg_pick_v2dir": "选择 v2rayN 目录",
        "dlg_pick_clashdir": "选择 Clash Verge 数据目录",
        "dlg_pick_yaml": "选择 Clash YAML 配置文件",
        "dlg_pick_xray": "选择 xray 可执行文件",
        "dlg_pick_sb": "选择 sing-box 可执行文件",
        "dlg_pick_mihomo": "选择 mihomo / verge-mihomo 可执行文件",
        "err_title": "错误",
        "warn_title": "提示",
        "done_title": "完成",
        "err_no_db": "未找到 guiConfigs/guiNDB.db\n仅支持 v2rayN 6.x/7.x 的 SQLite 配置。",
        "err_no_pyyaml": "缺少 PyYAML 库，请先执行：\n\npip install pyyaml\n\n然后重试。",
        "err_no_clash": "未找到 profiles.yaml 或有效的 Clash YAML 配置文件。",
        "err_read_fail": "读取失败",
        "err_no_socks": "缺少 SOCKS 支持库，请先执行：\n\npip install pysocks\n\n然后重新运行本程序。",
        "warn_no_src": "请至少勾选一个检测源（CF trace / ip-api / BrowserLeaks）",
        "warn_no_group": "请先读取并选择分组",
        "warn_no_nodes": "该分组下没有节点",
        "warn_no_xray": "请指定有效的 xray 可执行文件路径",
        "warn_no_mihomo": "请指定有效的 mihomo / verge-mihomo 可执行文件路径",
        "ask_no_sb_title": "缺少 sing-box",
        "ask_no_sb_msg": "该分组有 {n} 个 Hysteria2/TUIC/WireGuard 节点，需要 sing-box 内核，但路径未设置或无效。\n\n是否跳过这些节点继续测试？",
        "warn_no_results": "暂无结果",
        "info_exported": "已导出：{path}",
        "st_queued": "排队中",
        "st_testing": "测试中",
        "st_canceled": "已取消",
        "st_ok": "OK",
        "st_partial": "部分成功 ",
        "st_failed": "失败 ",
        "st_cached": "缓存({m}分钟前) ",
        "st_need_sb": "需要 sing-box（路径未设置/无效）",
        "st_bad_xray": "xray 路径无效",
        "st_bad_mihomo": "mihomo 路径无效",
        "st_unsup_proto": "不支持的协议",
        "st_wg_missing": "WireGuard 参数缺失(私钥/公钥/本地地址)",
        "st_start_fail": "{core} 启动失败{detail}",
        "st_warn_ip": "CF与ip-api的IP不一致",
        "st_warn_country": "两源国家不一致",
        "st_speed_fail": "测速失败:{err}",
        "st_exc": "异常 {err}",
        "err_429": "被限流(429)",
        "err_bl_parse": "HTTP {code}，未解析到数据（可能被 Cloudflare 拦截，请安装 curl_cffi）",
        "err_fast_appjs": "fast.com 未找到app.js",
        "err_fast_token": "fast.com 未找到token",
        "err_fast_targets": "fast.com 无测速服务器",
        "err_fast_zero": "下载0字节",
        "tip_text": """客户端模式
• v2rayN：读取 guiConfigs/guiNDB.db 中的分组，使用 xray / sing-box 内核测试
• Clash Verge：读取 Clash Verge 数据目录（profiles.yaml）或单个 .yaml 配置文件，使用 mihomo（verge-mihomo）内核测试

检测源（至少勾选一个，默认全勾）
• 只勾 CF trace：最快，只拿出口 IP 和命中的 Cloudflare 机房代码，没有频率限制，适合先快速筛一遍哪些节点活着
• ip-api + BrowserLeaks：双源地理位置交叉验证
• 三个全勾：出口 IP 以 CF trace 为准，位置双源对照，ip-api 列里还会附上 CF 机房代码

其他选项说明
• 并发：同时测试几个节点（每个并发会启动一个代理内核进程）。默认 6；节点多可调大，若出现"内核启动失败"或大量超时就调小
• 超时(秒)：每次网络请求最长等待时间，超过即判失败。默认 20；网络差可调到 30，想快速跳过坏节点可调到 10~15
• 保存原始响应到 ./debug：把各站点返回的原始内容存到程序目录下的 debug 文件夹，仅在结果为空或解析不对时勾选，用于排查
• fast.com 速度测试：每个节点再测一次下载速度。测速是逐个节点串行进行的（避免互相抢带宽），总耗时约 节点数 × 每节点秒数
• 每节点 N 秒：单个节点的测速下载时长。建议 8~10 秒，太短会偏低且波动大
• 完成后自动排序：测完自动按国家分组，组内速度从快到慢（国家取 ip-api，其次 BrowserLeaks，再次 CF 国家代码）

• 强制重测：默认 24 小时内测过的节点直接读缓存，不再联网；勾选后忽略缓存全部重测。失败的节点不会进缓存
• 同目录自动保存两个文件：v2rayn_geo_tester_config.json（界面设置）和 v2rayn_geo_tester_cache.json（结果缓存）

状态列中的 ⚠ 表示两个数据源结果不一致（IP 或国家），建议人工复核。
操作提示：双击本提示可复制全部内容；双击表格任意一行可复制该行。""",
    },
    "en": {
        "win_title": "v2rayN / Clash Verge Batch Node Exit Geo-Location Tester",
        "lang_btn": "中文",
        "client_mode": "Client",
        "v2rayn_dir": "v2rayN Dir",
        "clash_dir": "Clash Config",
        "browse": "Browse",
        "browse_yaml": "YAML",
        "load_groups": "Load Groups",
        "xray_path": "xray Path",
        "singbox_path": "sing-box Path",
        "mihomo_path": "mihomo Path",
        "group": "Group",
        "concurrency": "Threads",
        "timeout": "Timeout(s)",
        "save_debug": "Save raw responses to ./debug",
        "speed_test": "fast.com Speed Test",
        "per_node": "Per Node",
        "sec": "s",
        "auto_sort": "Auto-sort when done",
        "sources": "Sources",
        "force_retest": "Force retest (ignore 24h cache)",
        "start": "Start Test",
        "stop": "Stop",
        "sort_btn": "Sort by Country + Speed",
        "export_btn": "Export CSV",
        "col_idx": "#",
        "col_name": "Node Remark",
        "col_addr": "Server Address",
        "col_exit_ip": "Exit IP",
        "col_ipapi": "ip-api Location | ISP | CF Colo",
        "col_bl_country": "BrowserLeaks Country",
        "col_bl_city": "BrowserLeaks City",
        "col_speed": "Speed(Mbps)",
        "col_status": "Status",
        "ungrouped": "(Ungrouped)",
        "info_init_v2rayn": "Select your v2rayN directory (containing guiConfigs) and click 'Load Groups'",
        "info_init_clash": "Select your Clash Verge data directory or a YAML profile and click 'Load Groups'",
        "info_copied_tip": "Copied all help text to clipboard",
        "info_copied_row": "Copied entire row to clipboard",
        "info_loaded_v2": "Loaded {n} groups from DB: {path}",
        "info_loaded_clash": "Loaded {n} profile groups from: {path}",
        "info_stopping": "Stopping...",
        "info_progress": "Progress {done}/{total}",
        "info_done": "Completed: {done}/{total}",
        "dlg_pick_v2dir": "Select v2rayN Directory",
        "dlg_pick_clashdir": "Select Clash Verge Data Directory",
        "dlg_pick_yaml": "Select Clash YAML Config File",
        "dlg_pick_xray": "Select xray Executable",
        "dlg_pick_sb": "Select sing-box Executable",
        "dlg_pick_mihomo": "Select mihomo / verge-mihomo Executable",
        "err_title": "Error",
        "warn_title": "Notice",
        "done_title": "Done",
        "err_no_db": "guiConfigs/guiNDB.db not found.\nOnly v2rayN 6.x/7.x SQLite configs are supported.",
        "err_no_pyyaml": "PyYAML is missing. Please install it first:\n\npip install pyyaml\n\nand try again.",
        "err_no_clash": "profiles.yaml or valid Clash YAML profile not found.",
        "err_read_fail": "Failed to read",
        "err_no_socks": "SOCKS support library is missing. Please run:\n\npip install pysocks\n\nand restart the app.",
        "warn_no_src": "Please check at least one detection source (CF trace / ip-api / BrowserLeaks)",
        "warn_no_group": "Please load and select a group first",
        "warn_no_nodes": "No nodes found in this group",
        "warn_no_xray": "Please specify a valid xray executable path",
        "warn_no_mihomo": "Please specify a valid mihomo / verge-mihomo executable path",
        "ask_no_sb_title": "Missing sing-box",
        "ask_no_sb_msg": "This group has {n} Hysteria2/TUIC/WireGuard node(s) requiring sing-box, but its path is missing or invalid.\n\nSkip these nodes and continue?",
        "warn_no_results": "No results to export",
        "info_exported": "Exported to: {path}",
        "st_queued": "Queued",
        "st_testing": "Testing",
        "st_canceled": "Canceled",
        "st_ok": "OK",
        "st_partial": "Partial ",
        "st_failed": "Failed ",
        "st_cached": "Cached({m}m ago) ",
        "st_need_sb": "Requires sing-box (path missing/invalid)",
        "st_bad_xray": "Invalid xray path",
        "st_bad_mihomo": "Invalid mihomo path",
        "st_unsup_proto": "Unsupported protocol",
        "st_wg_missing": "Missing WireGuard params (private/public key or local IP)",
        "st_start_fail": "{core} failed to start{detail}",
        "st_warn_ip": "CF & ip-api IP mismatch",
        "st_warn_country": "Country mismatch between sources",
        "st_speed_fail": "Speed test failed:{err}",
        "st_exc": "Exception {err}",
        "err_429": "Rate limited (429)",
        "err_bl_parse": "HTTP {code}, no data parsed (possibly blocked by Cloudflare; install curl_cffi)",
        "err_fast_appjs": "fast.com app.js not found",
        "err_fast_token": "fast.com token not found",
        "err_fast_targets": "fast.com returned no test servers",
        "err_fast_zero": "Downloaded 0 bytes",
        "tip_text": """Client Mode
• v2rayN: Reads groups from guiConfigs/guiNDB.db and tests via xray / sing-box core
• Clash Verge: Reads Clash Verge data dir (profiles.yaml) or a single .yaml config and tests via mihomo (verge-mihomo)

Detection Sources (check at least one; all checked by default)
• CF trace only: Fastest; fetches exit IP and Cloudflare datacenter colo code with no rate limits—ideal for quick liveness checks
• ip-api + BrowserLeaks: Dual-source geo-location cross-validation
• All three checked: Exit IP prefers CF trace, dual-source geo comparison, plus CF colo appended to the ip-api column

Other Options
• Threads: Concurrent nodes tested at once (each spawns a proxy core process). Default 6; lower it if cores fail to start or time out
• Timeout(s): Max wait time per HTTP request. Default 20; increase to 30 on slow networks or lower to 10-15 to skip dead nodes faster
• Save raw responses to ./debug: Saves raw responses to ./debug for troubleshooting empty/malformed parses
• fast.com Speed Test: Measures download throughput per node sequentially (to avoid bandwidth contention). Total time ≈ nodes × seconds
• Per Node N s: Download duration per node. 8-10s recommended; shorter durations fluctuate more
• Auto-sort when done: Groups results by country and sorts fastest-first within each country (ip-api > BrowserLeaks > CF country)

• Force retest: By default, nodes tested within 24h are served from cache. Check to bypass cache. Failed nodes are never cached
• Two files auto-save in the app folder: v2rayn_geo_tester_config.json (UI settings) and v2rayn_geo_tester_cache.json (result cache)

⚠ in Status indicates an IP or country mismatch between two sources—manual check recommended.
Tip: Double-click this tooltip to copy all help text; double-click any table row to copy that row.""",
    },
}


def tr(lang, key, **kw):
    d = I18N.get(lang, I18N["zh"])
    s = d.get(key, I18N["zh"].get(key, key))
    return s.format(**kw) if kw else s


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa
        return default


def save_json(path, obj):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 读取 v2rayN 数据库与内核
# --------------------------------------------------------------------------
def find_db(v2rayn_dir):
    p = os.path.join(v2rayn_dir, "guiConfigs", "guiNDB.db")
    return p if os.path.isfile(p) else None


def find_xray(v2rayn_dir):
    names = ["xray.exe", "xray"]
    for base in (os.path.join(v2rayn_dir, "bin", "xray"), os.path.join(v2rayn_dir, "bin"), v2rayn_dir):
        for n in names:
            p = os.path.join(base, n)
            if os.path.isfile(p):
                return p
    hits = glob.glob(os.path.join(v2rayn_dir, "**", "xray*"), recursive=True)
    for h in hits:
        if os.path.isfile(h) and os.path.basename(h).lower() in ("xray.exe", "xray"):
            return h
    return shutil.which("xray") or ""


def find_singbox(v2rayn_dir):
    names = ["sing-box.exe", "sing-box"]
    for base in (os.path.join(v2rayn_dir, "bin", "sing_box"), os.path.join(v2rayn_dir, "bin", "sing-box"),
                 os.path.join(v2rayn_dir, "bin"), v2rayn_dir):
        for n in names:
            p = os.path.join(base, n)
            if os.path.isfile(p):
                return p
    for h in glob.glob(os.path.join(v2rayn_dir, "**", "sing-box*"), recursive=True):
        if os.path.isfile(h) and os.path.basename(h).lower() in names:
            return h
    return shutil.which("sing-box") or ""


def _read_rows(db_path, sql):
    tmp = tempfile.mktemp(suffix=".db")
    shutil.copy2(db_path, tmp)
    try:
        con = sqlite3.connect(tmp)
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql).fetchall()]
    finally:
        con.close()
        try:
            os.remove(tmp)
        except OSError:
            pass


def load_groups(db_path, ungrouped_label="（未分组）"):
    """返回 {分组ID: 分组名}，"" 表示未分组节点"""
    groups = {"": ungrouped_label}
    for r in _read_rows(db_path, "SELECT * FROM SubItem"):
        groups[r.get("Id")] = r.get("Remarks") or r.get("Id")
    return groups


def load_nodes(db_path, group_id):
    rows = _read_rows(db_path, "SELECT * FROM ProfileItem")
    return [r for r in rows if (r.get("Subid") or "") == group_id]


# --------------------------------------------------------------------------
# 读取 Clash Verge 配置与 mihomo 内核
# --------------------------------------------------------------------------
def default_clash_dir():
    candidates = []
    if IS_WIN:
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            candidates.extend([
                os.path.join(appdata, "io.github.clash-verge-rev.clash-verge-rev"),
                os.path.join(appdata, "clash-verge"),
            ])
    elif sys.platform == "darwin":
        home = os.path.expanduser("~")
        candidates.extend([
            os.path.join(home, "Library", "Application Support", "io.github.clash-verge-rev.clash-verge-rev"),
            os.path.join(home, "Library", "Application Support", "clash-verge"),
        ])
    else:
        home = os.path.expanduser("~")
        candidates.extend([
            os.path.join(home, ".local", "share", "io.github.clash-verge-rev.clash-verge-rev"),
            os.path.join(home, ".config", "clash-verge"),
        ])
    for c in candidates:
        if os.path.isdir(c):
            return c
    return ""


def find_mihomo(hint_dir=""):
    names = ["verge-mihomo.exe", "verge-mihomo", "mihomo.exe", "mihomo", "clash-meta.exe", "clash-meta"]
    search_dirs = []
    if hint_dir:
        d = os.path.dirname(hint_dir) if os.path.isfile(hint_dir) else hint_dir
        search_dirs.extend([d, os.path.join(d, "bin")])
    if IS_WIN:
        for env_k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(env_k, "")
            if base:
                search_dirs.extend([
                    os.path.join(base, "Clash Verge"),
                    os.path.join(base, "Clash Verge Rev"),
                    os.path.join(base, "Programs", "Clash Verge"),
                ])
    elif sys.platform == "darwin":
        search_dirs.extend([
            "/Applications/Clash Verge.app/Contents/MacOS",
            os.path.expanduser("~/Applications/Clash Verge.app/Contents/MacOS"),
        ])
    else:
        search_dirs.extend(["/usr/bin", "/usr/local/bin", "/opt/clash-verge"])

    for d in search_dirs:
        if not d or not os.path.isdir(d):
            continue
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    for n in ("verge-mihomo", "mihomo", "clash-meta"):
        w = shutil.which(n)
        if w:
            return w
    return ""


def load_clash_groups(target_path):
    """
    返回 ({group_key: group_name}, {group_key: yaml_file_path})
    支持：
      1) 单个 .yaml / .yml 文件
      2) Clash Verge 数据目录（含 profiles.yaml 与 profiles/ 子目录）
      3) 普通包含多个 .yaml / .yml 文件的目录
    """
    if yaml is None:
        raise RuntimeError("NO_PYYAML")
    p = target_path.strip()
    groups, files = {}, {}
    if os.path.isfile(p):
        name = os.path.basename(p)
        groups[p] = name
        files[p] = p
        return groups, files

    if not os.path.isdir(p):
        return groups, files

    prof_index = os.path.join(p, "profiles.yaml")
    prof_dir = os.path.join(p, "profiles")
    if os.path.isfile(prof_index):
        with open(prof_index, "r", encoding="utf-8") as f:
            doc = yaml.safe_load(f) or {}
        for item in doc.get("items") or []:
            if not isinstance(item, dict):
                continue
            itype = (item.get("type") or "").lower()
            if itype and itype not in ("remote", "local"):
                continue
            uid = str(item.get("uid") or "")
            fname = item.get("file") or (f"{uid}.yaml" if uid else "")
            if not fname:
                continue
            fpath = fname if os.path.isabs(fname) else os.path.join(prof_dir, fname)
            if not os.path.isfile(fpath) and uid:
                alt = os.path.join(prof_dir, f"{uid}.yaml")
                if os.path.isfile(alt):
                    fpath = alt
            if os.path.isfile(fpath):
                key = uid or fpath
                groups[key] = str(item.get("name") or fname)
                files[key] = fpath
        if groups:
            return groups, files

    # 回退：直接扫描目录中的 yaml 文件
    for fn in sorted(os.listdir(p)):
        if fn.lower().endswith((".yaml", ".yml")) and fn.lower() not in ("profiles.yaml", "clash-verge.yaml"):
            fp = os.path.join(p, fn)
            if os.path.isfile(fp):
                groups[fp] = fn
                files[fp] = fp
    return groups, files


def load_clash_nodes(yaml_path):
    if yaml is None:
        raise RuntimeError("NO_PYYAML")
    with open(yaml_path, "r", encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    proxies = doc.get("proxies") or []
    out = []
    for idx, px in enumerate(proxies):
        if not isinstance(px, dict):
            continue
        server = px.get("server")
        port = px.get("port")
        if not server or not port:
            continue
        name = str(px.get("name") or f"Proxy-{idx + 1}")
        px_copy = dict(px)
        px_copy["name"] = name
        out.append({
            "_client": "clash",
            "Remarks": name,
            "Address": str(server),
            "Port": int(port),
            "_clash_proxy": px_copy,
        })
    return out


# --------------------------------------------------------------------------
# 生成 xray 出站配置
# --------------------------------------------------------------------------
def _split(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def build_outbound(r):
    ctype = r.get("ConfigType")
    proto = CONFIG_TYPE.get(ctype)
    if not proto:
        return None
    addr, port = r.get("Address"), int(r.get("Port") or 0)
    uid, sec = r.get("Id") or "", r.get("Security") or ""

    if proto == "vmess":
        settings = {"vnext": [{"address": addr, "port": port, "users": [{
            "id": uid, "alterId": int(r.get("AlterId") or 0),
            "security": sec or "auto"}]}]}
    elif proto == "vless":
        user = {"id": uid, "encryption": sec or "none"}
        if r.get("Flow"):
            user["flow"] = r["Flow"]
        settings = {"vnext": [{"address": addr, "port": port, "users": [user]}]}
    elif proto == "trojan":
        settings = {"servers": [{"address": addr, "port": port, "password": uid}]}
    else:  # shadowsocks
        settings = {"servers": [{"address": addr, "port": port, "method": sec, "password": uid}]}

    net = (r.get("Network") or "tcp").lower()
    host, path, htype = r.get("RequestHost") or "", r.get("Path") or "", r.get("HeaderType") or "none"
    stream = {}
    xnet = {"h2": "http", "kcp": "kcp"}.get(net, net)
    stream["network"] = xnet

    if net == "ws":
        ws = {"path": path or "/"}
        if host:
            ws["headers"] = {"Host": host}
        stream["wsSettings"] = ws
    elif net == "grpc":
        stream["grpcSettings"] = {"serviceName": path, "multiMode": htype == "multi"}
    elif net == "h2":
        stream["httpSettings"] = {"path": path or "/", "host": _split(host)}
    elif net == "httpupgrade":
        stream["httpupgradeSettings"] = {"path": path or "/", "host": host}
    elif net == "xhttp":
        stream["xhttpSettings"] = {"path": path or "/", "host": host}
    elif net == "kcp":
        stream["kcpSettings"] = {"header": {"type": htype or "none"}, "seed": path}
    elif net == "tcp" and htype == "http":
        stream["tcpSettings"] = {"header": {"type": "http", "request": {
            "path": _split(path) or ["/"],
            "headers": {"Host": _split(host)}}}}

    ssec = (r.get("StreamSecurity") or "").lower()
    sni = r.get("Sni") or host or ""
    fp = r.get("Fingerprint") or ""
    if ssec == "tls":
        stream["security"] = "tls"
        tls = {"allowInsecure": str(r.get("AllowInsecure") or "").lower() in ("true", "1")}
        if sni:
            tls["serverName"] = sni
        if fp:
            tls["fingerprint"] = fp
        if r.get("Alpn"):
            tls["alpn"] = _split(r["Alpn"])
        stream["tlsSettings"] = tls
    elif ssec == "reality":
        stream["security"] = "reality"
        stream["realitySettings"] = {
            "serverName": sni, "fingerprint": fp or "chrome",
            "publicKey": r.get("PublicKey") or "", "shortId": r.get("ShortId") or "",
            "spiderX": r.get("SpiderX") or ""}

    return {"tag": "proxy", "protocol": proto, "settings": settings, "streamSettings": stream}


# --------------------------------------------------------------------------
# sing-box 配置（Hysteria2 / TUIC / WireGuard）
# --------------------------------------------------------------------------
def _pick(r, *keys):
    try:
        extra = json.loads(r.get("ProtoExtra") or "{}")
    except Exception:  # noqa
        extra = {}
    for k in keys:
        for d in (r, extra):
            v = d.get(k)
            if v not in (None, "", "none"):
                return v
    return ""


def _truthy(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def _sb_tls(r):
    tls = {"enabled": True, "insecure": _truthy(_pick(r, "AllowInsecure"))}
    sni = _pick(r, "Sni", "RequestHost")
    if sni:
        tls["server_name"] = sni
    alpn = _split(str(_pick(r, "Alpn")))
    if alpn:
        tls["alpn"] = alpn
    return tls


def _cidr(a):
    a = a.strip()
    return a if "/" in a else a + ("/128" if ":" in a else "/32")


def build_singbox_config(r, port, lang="zh"):
    """返回 (配置dict, 错误信息)"""
    kind = SINGBOX_TYPES.get(r.get("ConfigType"))
    addr, sport = r.get("Address"), int(r.get("Port") or 0)
    base = {"log": {"level": "error"},
            "inbounds": [{"type": "socks", "tag": "in", "listen": "127.0.0.1", "listen_port": port}]}
    direct = {"type": "direct", "tag": "direct"}

    if kind == "hysteria2":
        ob = {"type": "hysteria2", "tag": "proxy", "server": addr, "server_port": sport,
              "password": _pick(r, "Id", "Password"), "tls": _sb_tls(r)}
        obfs = _pick(r, "SalamanderPass", "ObfsPassword", "Path")
        if obfs:
            ob["obfs"] = {"type": "salamander", "password": str(obfs)}
        ports = str(_pick(r, "Ports", "PortHopping") or "")
        if ports:
            ob["server_ports"] = [x.strip().replace("-", ":") for x in ports.split(",") if x.strip()]
        base.update({"outbounds": [ob, direct], "route": {"final": "proxy"}})
        return base, ""

    if kind == "tuic":
        cc = str(_pick(r, "CongestionControl", "HeaderType") or "bbr")
        if cc not in ("bbr", "cubic", "new_reno"):
            cc = "bbr"
        ob = {"type": "tuic", "tag": "proxy", "server": addr, "server_port": sport,
              "uuid": _pick(r, "Id"), "password": _pick(r, "Security", "Password"),
              "congestion_control": cc, "udp_relay_mode": "native", "tls": _sb_tls(r)}
        base.update({"outbounds": [ob, direct], "route": {"final": "proxy"}})
        return base, ""

    if kind == "wireguard":
        priv = _pick(r, "Id", "PrivateKey")
        pub = _pick(r, "PublicKey", "WgPublicKey")
        local = _split(str(_pick(r, "RequestHost", "WgInterfaceAddress")))
        if not (priv and pub and local):
            return None, tr(lang, "st_wg_missing")
        peer = {"address": addr, "port": sport, "public_key": pub,
                "allowed_ips": ["0.0.0.0/0", "::/0"]}
        res = [int(x) for x in re.split(r"[,\s]+", str(_pick(r, "Path", "WgReserved") or "")) if x.isdigit()]
        if len(res) == 3:
            peer["reserved"] = res
        ep = {"type": "wireguard", "tag": "wg", "address": [_cidr(x) for x in local],
              "private_key": priv, "peers": [peer]}
        mtu = str(_pick(r, "ShortId", "WgMtu") or "")
        if mtu.isdigit():
            ep["mtu"] = int(mtu)
        base.update({"endpoints": [ep], "outbounds": [direct], "route": {"final": "wg"}})
        return base, ""

    return None, tr(lang, "st_unsup_proto")


def build_mihomo_config(r, port):
    px = dict(r["_clash_proxy"])
    px["name"] = "TEST_NODE"
    return {
        "mixed-port": port,
        "bind-address": "127.0.0.1",
        "mode": "rule",
        "log-level": "error",
        "ipv6": True,
        "proxies": [px],
        "proxy-groups": [
            {"name": "PROXY", "type": "select", "proxies": ["TEST_NODE"]}
        ],
        "rules": ["MATCH,PROXY"],
    }


# --------------------------------------------------------------------------
# 通过代理查询 Cloudflare trace / ip-api / BrowserLeaks
# --------------------------------------------------------------------------
def http_get(url, proxy, headers, timeout, impersonate=False):
    proxies = {"http": proxy, "https": proxy}
    if impersonate and cffi_requests is not None:
        return cffi_requests.get(url, proxies=proxies, headers=headers,
                                 timeout=timeout, impersonate="chrome")
    return requests.get(url, proxies=proxies, headers=headers, timeout=timeout)


def query_cf_trace(proxy, timeout, debug_dir=None):
    try:
        r = http_get("https://www.cloudflare.com/cdn-cgi/trace", proxy,
                     {"User-Agent": UA_BROWSER}, timeout)
        if debug_dir:
            _dump(debug_dir, "cf_trace.txt", r.text)
        d = dict(l.split("=", 1) for l in r.text.splitlines() if "=" in l)
        if d.get("ip"):
            return {"ip": d["ip"], "colo": d.get("colo", ""), "loc": d.get("loc", "")}
        return {"error": f"HTTP {r.status_code}"}
    except Exception as e:  # noqa
        return {"error": type(e).__name__}


def query_ipapi(proxy, timeout, debug_dir=None, lang="zh"):
    try:
        r = http_get("http://ip-api.com/json/?lang=en&fields=status,message,country,"
                     "countryCode,regionName,city,isp,query", proxy,
                     {"User-Agent": UA_BROWSER}, timeout)
        if debug_dir:
            _dump(debug_dir, "ipapi.json", r.text)
        if r.status_code == 429:
            return {"error": tr(lang, "err_429")}
        j = r.json()
        if j.get("status") != "success":
            return {"error": j.get("message") or f"HTTP {r.status_code}"}
        return {"ip": j.get("query", ""), "country": j.get("country", ""),
                "region": j.get("regionName", ""), "city": j.get("city", ""),
                "isp": j.get("isp", "")}
    except Exception as e:  # noqa
        return {"error": type(e).__name__}


def _bl_field(page, label):
    pat = (r"<td[^>]*>\s*(?:<[^>]+>\s*)*" + re.escape(label) +
           r"\s*(?:<[^>]+>\s*)*</td>\s*<td[^>]*>(.*?)</td>")
    m = re.search(pat, page, re.S | re.I)
    if not m:
        return ""
    v = re.sub(r"<[^>]+>", " ", m.group(1))
    return re.sub(r"\s+", " ", htmlmod.unescape(v)).strip()


def query_browserleaks(proxy, timeout, debug_dir=None, lang="zh"):
    try:
        r = http_get("https://browserleaks.com/ip", proxy,
                     {"User-Agent": UA_BROWSER, "Accept-Language": "en-US,en;q=0.9"},
                     timeout, impersonate=True)
        page = r.text
        if debug_dir:
            _dump(debug_dir, "browserleaks.html", page)
        res = {
            "ip": _bl_field(page, "IP Address"),
            "country": _bl_field(page, "Country"),
            "region": _bl_field(page, "State/Region"),
            "city": _bl_field(page, "City"),
        }
        if not (res["country"] or res["city"]):
            return {"error": tr(lang, "err_bl_parse", code=r.status_code)}
        return res
    except Exception as e:  # noqa
        return {"error": type(e).__name__}


SPEED_LOCK = threading.Lock()


def fast_speed(proxy, duration, timeout, stop_evt, lang="zh"):
    proxies = {"http": proxy, "https": proxy}
    hdr = {"User-Agent": UA_BROWSER}
    try:
        page = requests.get("https://fast.com", proxies=proxies, headers=hdr, timeout=timeout)
        m = re.search(r'src="(/app-[^"]+\.js)"', page.text)
        if not m:
            return {"error": tr(lang, "err_fast_appjs")}
        js = requests.get("https://fast.com" + m.group(1), proxies=proxies, headers=hdr,
                          timeout=timeout).text
        t = re.search(r'token:"([^"]+)"', js)
        if not t:
            return {"error": tr(lang, "err_fast_token")}
        api = requests.get("https://api.fast.com/netflix/speedtest/v2",
                           params={"https": "true", "token": t.group(1), "urlCount": 5},
                           proxies=proxies, headers=hdr, timeout=timeout).json()
        urls = [x["url"] for x in api.get("targets", []) if x.get("url")]
        if not urls:
            return {"error": tr(lang, "err_fast_targets")}
    except Exception as e:  # noqa
        return {"error": f"fast.com {type(e).__name__}"}

    counts = [0] * len(urls)
    t0 = time.time()
    deadline = t0 + duration

    def worker(idx, url):
        while time.time() < deadline and not stop_evt.is_set():
            try:
                with requests.get(url, headers={"Range": "bytes=0-26214400", **hdr},
                                  proxies=proxies, stream=True, timeout=timeout) as resp:
                    for chunk in resp.iter_content(65536):
                        counts[idx] += len(chunk)
                        if time.time() >= deadline or stop_evt.is_set():
                            break
            except Exception:  # noqa
                time.sleep(0.3)

    ths = [threading.Thread(target=worker, args=(i, u), daemon=True) for i, u in enumerate(urls)]
    for th in ths:
        th.start()
    for th in ths:
        th.join(duration + timeout + 2)
    elapsed = max(time.time() - t0, 0.001)
    total = sum(counts)
    if total == 0:
        return {"error": tr(lang, "err_fast_zero")}
    return {"mbps": round(total * 8 / elapsed / 1e6, 2)}


def _dump(d, name, text):
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{int(time.time()*1000)}_{name}"), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 单节点测试
# --------------------------------------------------------------------------
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _tail_log(path):
    try:
        with open(path, "rb") as f:
            t = f.read()[-800:].decode("utf-8", "ignore")
        t = re.sub(r"\x1b\[[0-9;]*m", "", t)
        lines = [x.strip() for x in t.splitlines() if x.strip()]
        return (": " + lines[-1][:140]) if lines else ""
    except OSError:
        return ""


def test_node(row, cores, timeout, stop_evt, debug_dir=None, speed_opts=None, src=None, lang="zh"):
    src = src or {"cf": True, "ipapi": True, "bl": True}
    res = {"name": row.get("Remarks") or "", "addr": f"{row.get('Address')}:{row.get('Port')}",
           "exit_ip": "", "ipapi": "", "bl_country": "", "bl_city": "", "country": "",
           "speed": None, "status": "", "_st_meta": None}
    if stop_evt.is_set():
        res["status"] = tr(lang, "st_canceled")
        res["_st_meta"] = ("simple", "st_canceled")
        return res

    port = free_port()
    work_dir = None
    if row.get("_client") == "clash":
        core, core_name = cores.get("mihomo") or "", "mihomo"
        if not (core and os.path.isfile(core)):
            res["status"] = tr(lang, "st_bad_mihomo")
            res["_st_meta"] = ("simple", "st_bad_mihomo")
            return res
        cfg = build_mihomo_config(row, port)
        work_dir = tempfile.mkdtemp(prefix="mihomo_test_")
        tmp = os.path.join(work_dir, "config.json")
        cmd = [core, "-d", work_dir, "-f", tmp]
    elif row.get("ConfigType") in SINGBOX_TYPES:
        core, core_name = cores.get("singbox") or "", "sing-box"
        if not (core and os.path.isfile(core)):
            res["status"] = tr(lang, "st_need_sb")
            res["_st_meta"] = ("simple", "st_need_sb")
            return res
        cfg, err = build_singbox_config(row, port, lang)
        if cfg is None:
            res["status"] = err
            return res
        tmp = tempfile.mktemp(suffix=".json")
        cmd = [core, "run", "-c", tmp]
    else:
        core, core_name = cores.get("xray") or "", "xray"
        ob = build_outbound(row)
        if ob is None:
            res["status"] = tr(lang, "st_unsup_proto")
            res["_st_meta"] = ("simple", "st_unsup_proto")
            return res
        if not (core and os.path.isfile(core)):
            res["status"] = tr(lang, "st_bad_xray")
            res["_st_meta"] = ("simple", "st_bad_xray")
            return res
        cfg = {"log": {"loglevel": "error"},
               "inbounds": [{"listen": "127.0.0.1", "port": port, "protocol": "socks",
                             "settings": {"udp": False}}],
               "outbounds": [ob]}
        tmp = tempfile.mktemp(suffix=".json")
        cmd = [core, "run", "-c", tmp]

    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    errp = tempfile.mktemp(suffix=".log")

    proc, ef = None, None
    try:
        ef = open(errp, "wb")
        kw = {"creationflags": 0x08000000} if IS_WIN else {}
        proc = subprocess.Popen(cmd, stdout=ef, stderr=subprocess.STDOUT, **kw)
        up = False
        for _ in range(80):
            if proc.poll() is not None:
                break
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                up = True
                break
            except OSError:
                time.sleep(0.1)
        if not up:
            detail = _tail_log(errp)
            res["status"] = tr(lang, "st_start_fail", core=core_name, detail=detail)
            res["_st_meta"] = ("start_fail", core_name, detail)
            return res

        proxy = f"socks5h://127.0.0.1:{port}"
        cf = query_cf_trace(proxy, timeout, debug_dir) if src["cf"] else None
        ia = query_ipapi(proxy, timeout, debug_dir, lang) if src["ipapi"] else None
        bl = query_browserleaks(proxy, timeout, debug_dir, lang) if src["bl"] else None

        def ok(x):
            return x is not None and "error" not in x

        for x in (cf, ia, bl):
            if ok(x) and x.get("ip"):
                res["exit_ip"] = x["ip"]
                break

        parts = []
        if ok(ia):
            loc = ", ".join(v for v in (ia["country"], ia["region"], ia["city"]) if v)
            parts.append(loc + (f" | {ia['isp']}" if ia["isp"] else ""))
        if ok(cf):
            parts.append("CF:" + cf["colo"] + (f"({cf['loc']})" if cf["loc"] else ""))
        res["ipapi"] = " | ".join(parts)

        if ok(bl):
            res["bl_country"] = bl["country"]
            res["bl_city"] = ", ".join(v for v in (bl["city"], bl["region"]) if v)

        res["country"] = (ia["country"] if ok(ia) else "") or (bl["country"] if ok(bl) else "") \
            or (cf["loc"] if ok(cf) else "")

        errs = []
        for tag, x in (("CF", cf), ("ip-api", ia), ("BL", bl)):
            if x is not None and "error" in x:
                errs.append(f"{tag}:{x['error']}")
        n_ok = sum(1 for x in (cf, ia, bl) if ok(x))
        if not errs:
            st = tr(lang, "st_ok")
        else:
            prefix = tr(lang, "st_partial") if n_ok else tr(lang, "st_failed")
            st = prefix + "; ".join(errs)

        warn_keys = []
        if ok(cf) and ok(ia) and ia.get("ip") and ia["ip"] != cf["ip"]:
            warn_keys.append("st_warn_ip")
        if ok(ia) and ok(bl) and ia["country"] and bl["country"] \
                and ia["country"].lower() != bl["country"].lower():
            warn_keys.append("st_warn_country")
        if warn_keys:
            st += " | ⚠" + ",".join(tr(lang, wk) for wk in warn_keys)

        sp_err = None
        if speed_opts and speed_opts.get("on") and n_ok > 0 and not stop_evt.is_set():
            with SPEED_LOCK:
                sp = fast_speed(proxy, speed_opts["duration"], timeout, stop_evt, lang) \
                    if not stop_evt.is_set() else {"error": tr(lang, "st_canceled")}
            if "error" in sp:
                sp_err = sp["error"]
                st += " | " + tr(lang, "st_speed_fail", err=sp_err)
            else:
                res["speed"] = sp["mbps"]

        res["status"] = st
        res["_st_meta"] = ("result", n_ok, errs, warn_keys, sp_err)
    except Exception as e:  # noqa
        res["status"] = tr(lang, "st_exc", err=type(e).__name__)
        res["_st_meta"] = ("exc", type(e).__name__)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except Exception:  # noqa
                proc.kill()
        if ef:
            ef.close()
        for fp in (tmp, errp):
            try:
                os.remove(fp)
            except OSError:
                pass
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
    return res


def format_status_meta(meta, lang, cache_mins=None):
    if not meta:
        return None
    kind = meta[0]
    if kind == "simple":
        base = tr(lang, meta[1])
    elif kind == "start_fail":
        base = tr(lang, "st_start_fail", core=meta[1], detail=meta[2])
    elif kind == "exc":
        base = tr(lang, "st_exc", err=meta[1])
    elif kind == "result":
        _, n_ok, errs, warn_keys, sp_err = meta
        if not errs:
            base = tr(lang, "st_ok")
        else:
            prefix = tr(lang, "st_partial") if n_ok else tr(lang, "st_failed")
            base = prefix + "; ".join(errs)
        if warn_keys:
            base += " | ⚠" + ",".join(tr(lang, wk) for wk in warn_keys)
        if sp_err:
            base += " | " + tr(lang, "st_speed_fail", err=sp_err)
    else:
        return None
    if cache_mins is not None:
        return tr(lang, "st_cached", m=cache_mins) + base
    return base


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
class App(tk.Tk):
    COLS = [("idx", 40), ("name", 200), ("addr", 170),
            ("exit_ip", 130), ("ipapi", 330),
            ("bl_country", 140), ("bl_city", 160),
            ("speed", 90), ("status", 260)]

    def __init__(self):
        super().__init__()
        self.lang = "zh"
        self.geometry("1280x650")
        self.q = queue.Queue()
        self.stop_evt = threading.Event()
        self.groups = {}
        self.clash_files = {}
        self.results = []
        self.cache = {k: v for k, v in load_json(CACHE_FILE, {}).items()
                      if isinstance(v, dict) and time.time() - v.get("ts", 0) <= CACHE_TTL}
        self._run_src = {}
        self._info_state = ("info_init_v2rayn", {})
        self._build()
        self._load_config()
        self._apply_lang()
        self._apply_mode_ui(init=True)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._pump)

    def t(self, key, **kw):
        return tr(self.lang, key, **kw)

    def _build(self):
        top = ttk.Frame(self, padding=6)
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)

        self.v_mode = tk.StringVar(value="v2rayn")
        self.v_dir = tk.StringVar()
        self.v_clash_dir = tk.StringVar()
        self.v_xray = tk.StringVar()
        self.v_sb = tk.StringVar()
        self.v_mihomo = tk.StringVar()
        self.v_force = tk.BooleanVar(value=False)
        self.v_group = tk.StringVar()
        self.v_thr = tk.IntVar(value=6)
        self.v_to = tk.IntVar(value=20)
        self.v_debug = tk.BooleanVar(value=False)
        self.v_speed = tk.BooleanVar(value=False)
        self.v_dur = tk.IntVar(value=8)
        self.v_autosort = tk.BooleanVar(value=True)
        self.v_cf = tk.BooleanVar(value=True)
        self.v_ipapi = tk.BooleanVar(value=True)
        self.v_bl = tk.BooleanVar(value=True)
        self.tip, self.tip_lb, self._hide_job = None, None, None

        # Row 0: 客户端模式切换 + 右上角中英切换按钮
        self.lb_mode = ttk.Label(top)
        self.lb_mode.grid(row=0, column=0, sticky="e", pady=(0, 3))
        mode_f = ttk.Frame(top)
        mode_f.grid(row=0, column=1, sticky="w", padx=4, pady=(0, 3))
        ttk.Radiobutton(mode_f, text="v2rayN", value="v2rayn", variable=self.v_mode,
                        command=self._on_mode_change).pack(side="left", padx=(0, 12))
        ttk.Radiobutton(mode_f, text="Clash Verge", value="clash", variable=self.v_mode,
                        command=self._on_mode_change).pack(side="left")

        self.b_lang = ttk.Button(top, width=9, command=self.toggle_lang)
        self.b_lang.grid(row=0, column=4, sticky="e", padx=(8, 0), pady=(0, 3))

        # Row 1: 目录 / YAML 配置
        self.lb_dir = ttk.Label(top)
        self.lb_dir.grid(row=1, column=0, sticky="e")
        self.ent_dir = ttk.Entry(top, textvariable=self.v_dir, width=60)
        self.ent_dir.grid(row=1, column=1, sticky="ew", padx=4)
        dir_btns = ttk.Frame(top)
        dir_btns.grid(row=1, column=2, columnspan=2, sticky="w")
        self.b_browse_dir = ttk.Button(dir_btns, command=self.pick_dir)
        self.b_browse_dir.pack(side="left")
        self.b_browse_yaml = ttk.Button(dir_btns, command=self.pick_yaml)
        self.b_load = ttk.Button(dir_btns, command=self.load)
        self.b_load.pack(side="left", padx=4)

        # Row 2: xray / mihomo 路径
        self.lb_core1 = ttk.Label(top)
        self.lb_core1.grid(row=2, column=0, sticky="e")
        self.ent_core1 = ttk.Entry(top, textvariable=self.v_xray, width=60)
        self.ent_core1.grid(row=2, column=1, sticky="ew", padx=4, pady=3)
        self.b_core1 = ttk.Button(top, command=self.pick_core1)
        self.b_core1.grid(row=2, column=2, sticky="w")

        # Row 3: sing-box 路径（仅 v2rayN 模式显示）
        self.lb_sb = ttk.Label(top)
        self.ent_sb = ttk.Entry(top, textvariable=self.v_sb, width=60)
        self.b_sb = ttk.Button(top, command=self.pick_singbox)
        self.lb_sb.grid(row=3, column=0, sticky="e")
        self.ent_sb.grid(row=3, column=1, sticky="ew", padx=4, pady=3)
        self.b_sb.grid(row=3, column=2, sticky="w")

        # Row 4: 分组
        self.lb_group = ttk.Label(top)
        self.lb_group.grid(row=4, column=0, sticky="e")
        self.cb = ttk.Combobox(top, textvariable=self.v_group, state="readonly", width=42)
        self.cb.grid(row=4, column=1, sticky="w", padx=4)

        # Row 5: 并发 / 超时 / debug / 测速 / 自动排序 + 操作按钮
        opt = ttk.Frame(top)
        opt.grid(row=5, column=1, sticky="w", pady=3)
        self.lb_thr = ttk.Label(opt)
        self.lb_thr.pack(side="left")
        ttk.Spinbox(opt, from_=1, to=30, textvariable=self.v_thr, width=4).pack(side="left", padx=4)
        self.lb_to = ttk.Label(opt)
        self.lb_to.pack(side="left")
        ttk.Spinbox(opt, from_=5, to=60, textvariable=self.v_to, width=4).pack(side="left", padx=4)
        self.ck_debug = ttk.Checkbutton(opt, variable=self.v_debug)
        self.ck_debug.pack(side="left", padx=10)
        self.ck_speed = ttk.Checkbutton(opt, variable=self.v_speed)
        self.ck_speed.pack(side="left", padx=6)
        self.lb_per_node = ttk.Label(opt)
        self.lb_per_node.pack(side="left")
        ttk.Spinbox(opt, from_=3, to=30, textvariable=self.v_dur, width=4).pack(side="left", padx=2)
        self.lb_sec = ttk.Label(opt)
        self.lb_sec.pack(side="left")
        self.ck_autosort = ttk.Checkbutton(opt, variable=self.v_autosort)
        self.ck_autosort.pack(side="left", padx=10)

        btn = ttk.Frame(top)
        btn.grid(row=5, column=2, columnspan=3, sticky="w")
        self.b_start = ttk.Button(btn, command=self.start)
        self.b_start.pack(side="left")
        self.b_stop = ttk.Button(btn, command=self.stop, state="disabled")
        self.b_stop.pack(side="left", padx=4)
        self.b_sort = ttk.Button(btn, command=self.sort_rows)
        self.b_sort.pack(side="left", padx=4)
        self.b_export = ttk.Button(btn, command=self.export)
        self.b_export.pack(side="left")

        # Row 6: 检测源 + 灯泡 + 强制重测
        srcf = ttk.Frame(top)
        srcf.grid(row=6, column=1, sticky="w", pady=2)
        self.lb_src = ttk.Label(srcf)
        self.lb_src.pack(side="left")
        ttk.Checkbutton(srcf, text="CF trace", variable=self.v_cf).pack(side="left", padx=6)
        ttk.Checkbutton(srcf, text="ip-api", variable=self.v_ipapi).pack(side="left", padx=6)
        ttk.Checkbutton(srcf, text="BrowserLeaks", variable=self.v_bl).pack(side="left", padx=6)
        self.bulb = tk.Canvas(srcf, width=20, height=24, highlightthickness=0, cursor="hand2")
        self.bulb.create_oval(3, 2, 17, 15, fill="#FFD43B", outline="#E0A800", width=2)
        self.bulb.create_rectangle(7, 15, 13, 18, fill="#C8C8C8", outline="#808080")
        self.bulb.create_rectangle(8, 18, 12, 21, fill="#8A8A8A", outline="#606060")
        self.bulb.create_arc(6, 5, 12, 11, start=90, extent=100, style="arc", outline="#FFF3B0", width=2)
        self.bulb.pack(side="left", padx=6)
        self.ck_force = ttk.Checkbutton(srcf, variable=self.v_force)
        self.ck_force.pack(side="left", padx=10)
        self.bulb.bind("<Enter>", self._tip_show)
        self.bulb.bind("<Leave>", self._tip_sched)
        self.bulb.bind("<Double-1>", self._copy_tip)

        # 表格
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True, padx=6, pady=4)
        self.tv = ttk.Treeview(frm, columns=[c[0] for c in self.COLS], show="headings")
        for k, w in self.COLS:
            self.tv.column(k, width=w, anchor="w")
        self.tv.bind("<Double-1>", self._copy_row)
        self.tv.tag_configure("g0", background="#ffffff")
        self.tv.tag_configure("g1", background="#eaf1fb")
        sb = ttk.Scrollbar(frm, command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        self.tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.v_info = tk.StringVar()
        ttk.Label(self, textvariable=self.v_info, padding=4).pack(fill="x")

    def _set_info(self, key, **kw):
        self._info_state = (key, kw)
        self.v_info.set(self.t(key, **kw))

    def toggle_lang(self):
        self.lang = "en" if self.lang == "zh" else "zh"
        self._apply_lang()

    def _apply_lang(self):
        is_clash = self.v_mode.get() == "clash"
        self.title(self.t("win_title"))
        self.b_lang.config(text=self.t("lang_btn"))
        self.lb_mode.config(text=self.t("client_mode"))
        self.lb_dir.config(text=self.t("clash_dir" if is_clash else "v2rayn_dir"))
        self.b_browse_dir.config(text=self.t("browse"))
        self.b_browse_yaml.config(text=self.t("browse_yaml"))
        self.b_load.config(text=self.t("load_groups"))
        self.lb_core1.config(text=self.t("mihomo_path" if is_clash else "xray_path"))
        self.b_core1.config(text=self.t("browse"))
        self.lb_sb.config(text=self.t("singbox_path"))
        self.b_sb.config(text=self.t("browse"))
        self.lb_group.config(text=self.t("group"))
        self.lb_thr.config(text=self.t("concurrency"))
        self.lb_to.config(text=self.t("timeout"))
        self.ck_debug.config(text=self.t("save_debug"))
        self.ck_speed.config(text=self.t("speed_test"))
        self.lb_per_node.config(text=self.t("per_node"))
        self.lb_sec.config(text=self.t("sec"))
        self.ck_autosort.config(text=self.t("auto_sort"))
        self.lb_src.config(text=self.t("sources"))
        self.ck_force.config(text=self.t("force_retest"))
        self.b_start.config(text=self.t("start"))
        self.b_stop.config(text=self.t("stop"))
        self.b_sort.config(text=self.t("sort_btn"))
        self.b_export.config(text=self.t("export_btn"))

        for k, _ in self.COLS:
            self.tv.heading(k, text=self.t(f"col_{k}"))

        if not is_clash and "" in self.groups:
            cur_idx = self.cb.current()
            self.groups[""] = self.t("ungrouped")
            self.cb["values"] = [f"{n}  [{i[:8]}]" if i else n for i, n in self.groups.items()]
            if cur_idx >= 0:
                self.cb.current(cur_idx)

        data = dict(self.results)
        for iid in self.tv.get_children():
            idx = int(iid)
            r = data.get(idx)
            if r:
                new_st = format_status_meta(r.get("_st_meta"), self.lang, r.get("_cache_mins"))
                if new_st:
                    r["status"] = new_st
                    self.tv.set(iid, "status", new_st)
            else:
                cur_st = self.tv.set(iid, "status")
                if cur_st in (I18N["zh"]["st_queued"], I18N["en"]["st_queued"]):
                    self.tv.set(iid, "status", self.t("st_queued"))
                elif cur_st in (I18N["zh"]["st_testing"], I18N["en"]["st_testing"]):
                    self.tv.set(iid, "status", self.t("st_testing"))

        k, kw = self._info_state
        self.v_info.set(self.t(k, **kw))
        if self.tip_lb:
            self.tip_lb.config(text=self.t("tip_text"))

    def _on_mode_change(self):
        self._apply_mode_ui(init=False)

    def _apply_mode_ui(self, init=False):
        is_clash = self.v_mode.get() == "clash"
        self.groups = {}
        self.clash_files = {}
        self.cb["values"] = []
        self.v_group.set("")

        if is_clash:
            self.ent_dir.config(textvariable=self.v_clash_dir)
            self.ent_core1.config(textvariable=self.v_mihomo)
            self.b_browse_yaml.pack(side="left", padx=(4, 0), before=self.b_load)
            self.lb_sb.grid_remove()
            self.ent_sb.grid_remove()
            self.b_sb.grid_remove()
            if not self.v_clash_dir.get().strip():
                d = default_clash_dir()
                if d:
                    self.v_clash_dir.set(d)
            if not self.v_mihomo.get().strip():
                m = find_mihomo(self.v_clash_dir.get().strip())
                if m:
                    self.v_mihomo.set(m)
            self._set_info("info_init_clash")
            if self.v_clash_dir.get().strip():
                self.load(silent=True)
        else:
            self.ent_dir.config(textvariable=self.v_dir)
            self.ent_core1.config(textvariable=self.v_xray)
            self.b_browse_yaml.pack_forget()
            self.lb_sb.grid(row=3, column=0, sticky="e")
            self.ent_sb.grid(row=3, column=1, sticky="ew", padx=4, pady=3)
            self.b_sb.grid(row=3, column=2, sticky="w")
            self._set_info("info_init_v2rayn")
            if not init and self.v_dir.get().strip():
                self.load(silent=True)

        self._apply_lang()

    # ---- 提示气泡（鼠标停在灯泡上显示，双击复制全部）----
    def _tip_show(self, _=None):
        self._tip_cancel()
        if self.tip:
            return
        x = self.bulb.winfo_rootx()
        y = self.bulb.winfo_rooty() + self.bulb.winfo_height()
        x = max(0, min(x, self.winfo_screenwidth() - 620))
        t = tk.Toplevel(self)
        t.wm_overrideredirect(True)
        t.wm_geometry(f"+{x}+{y}")
        try:
            t.attributes("-topmost", True)
        except tk.TclError:
            pass
        lb = tk.Label(t, text=self.t("tip_text"), justify="left", background="#FFFBE6", relief="solid",
                      borderwidth=1, padx=10, pady=8, wraplength=580)
        lb.pack()
        for w in (t, lb):
            w.bind("<Enter>", self._tip_cancel)
            w.bind("<Leave>", self._tip_sched)
            w.bind("<Double-1>", self._copy_tip)
        self.tip, self.tip_lb = t, lb

    def _tip_sched(self, _=None):
        self._tip_cancel()
        self._hide_job = self.after(250, self._tip_hide)

    def _tip_cancel(self, _=None):
        if self._hide_job:
            self.after_cancel(self._hide_job)
            self._hide_job = None

    def _tip_hide(self):
        if self.tip:
            self.tip.destroy()
            self.tip, self.tip_lb = None, None

    def _copy_tip(self, _=None):
        self.clipboard_clear()
        self.clipboard_append(self.t("tip_text"))
        self._set_info("info_copied_tip")

    def _copy_row(self, ev):
        iid = self.tv.identify_row(ev.y)
        if iid:
            self.clipboard_clear()
            self.clipboard_append("\t".join(str(v) for v in self.tv.item(iid, "values")))
            self._set_info("info_copied_row")

    def pick_dir(self):
        is_clash = self.v_mode.get() == "clash"
        d = filedialog.askdirectory(title=self.t("dlg_pick_clashdir" if is_clash else "dlg_pick_v2dir"))
        if d:
            if is_clash:
                self.v_clash_dir.set(d)
            else:
                self.v_dir.set(d)
            self.load()

    def pick_yaml(self):
        f = filedialog.askopenfilename(title=self.t("dlg_pick_yaml"),
                                       filetypes=[("YAML", "*.yaml *.yml"), ("All", "*.*")])
        if f:
            self.v_clash_dir.set(f)
            self.load()

    def pick_core1(self):
        is_clash = self.v_mode.get() == "clash"
        f = filedialog.askopenfilename(title=self.t("dlg_pick_mihomo" if is_clash else "dlg_pick_xray"))
        if f:
            if is_clash:
                self.v_mihomo.set(f)
            else:
                self.v_xray.set(f)

    def pick_singbox(self):
        f = filedialog.askopenfilename(title=self.t("dlg_pick_sb"))
        if f:
            self.v_sb.set(f)

    def _cfg_vars(self):
        return {"mode": self.v_mode, "v2rayn_dir": self.v_dir, "clash_dir": self.v_clash_dir,
                "xray": self.v_xray, "singbox": self.v_sb, "mihomo": self.v_mihomo,
                "thr": self.v_thr, "timeout": self.v_to, "debug": self.v_debug,
                "speed": self.v_speed, "dur": self.v_dur, "autosort": self.v_autosort,
                "cf": self.v_cf, "ipapi": self.v_ipapi, "bl": self.v_bl, "force": self.v_force}

    def _load_config(self):
        cfg = load_json(CONFIG_FILE, {})
        if cfg.get("lang") in ("zh", "en"):
            self.lang = cfg["lang"]
        for k, v in self._cfg_vars().items():
            if k in cfg:
                try:
                    v.set(cfg[k])
                except (tk.TclError, ValueError):
                    pass
        size = cfg.get("size")
        if isinstance(size, str) and re.match(r"^\d+x\d+$", size):
            self.geometry(size)
        is_clash = self.v_mode.get() == "clash"
        target = self.v_clash_dir.get().strip() if is_clash else self.v_dir.get().strip()
        saved_gid = cfg.get("clash_group_id" if is_clash else "group_id")
        if target:
            self.load(silent=True, select_gid=saved_gid)

    def _save_config(self):
        cfg = load_json(CONFIG_FILE, {})
        for k, v in self._cfg_vars().items():
            try:
                cfg[k] = v.get()
            except (tk.TclError, ValueError):
                pass
        cfg["lang"] = self.lang
        if self.v_mode.get() == "clash":
            cfg["clash_group_id"] = self._gid()
        else:
            cfg["group_id"] = self._gid()
        cfg["size"] = f"{self.winfo_width()}x{self.winfo_height()}"
        save_json(CONFIG_FILE, cfg)

    def on_close(self):
        self.stop_evt.set()
        self._save_config()
        save_json(CACHE_FILE, self.cache)
        self.destroy()

    # ---- 结果缓存 ----
    @staticmethod
    def _cache_key(n):
        if n.get("_client") == "clash":
            return f"clash:{n.get('Remarks') or ''}@{n.get('Address')}:{n.get('Port')}"
        return f"{n.get('Address')}:{n.get('Port')}"

    def cache_lookup(self, n, src, sp):
        e = self.cache.get(self._cache_key(n))
        if not e or time.time() - e.get("ts", 0) > CACHE_TTL:
            return None
        es = e.get("src", {})
        if any(src[k] and not es.get(k) for k in src):
            return None
        r = dict(e["res"])
        if sp["on"] and r.get("speed") is None:
            return None
        mins = int((time.time() - e["ts"]) / 60)
        r["name"] = n.get("Remarks") or ""
        r["_cache_mins"] = mins
        r["_cached"] = True
        meta = e.get("meta")
        r["_st_meta"] = meta
        fmt = format_status_meta(meta, self.lang, mins)
        r["status"] = fmt if fmt else (self.t("st_cached", m=mins) + r.get("status", ""))
        return r

    def cache_store(self, r, cache_key):
        if r.get("_cached") or not r.get("exit_ip"):
            return
        old = self.cache.get(cache_key)
        res = {k: r[k] for k in ("name", "addr", "exit_ip", "ipapi", "bl_country", "bl_city",
                                 "country", "speed", "status")}
        if res["speed"] is None and old and time.time() - old.get("ts", 0) <= CACHE_TTL:
            res["speed"] = old["res"].get("speed")
        self.cache[cache_key] = {
            "ts": time.time(),
            "src": dict(self._run_src),
            "res": res,
            "meta": r.get("_st_meta"),
        }

    def load(self, silent=False, select_gid=None):
        if self.v_mode.get() == "clash":
            d = self.v_clash_dir.get().strip() or default_clash_dir()
            if d and not self.v_clash_dir.get().strip():
                self.v_clash_dir.set(d)
            if not d:
                if not silent:
                    messagebox.showerror(self.t("err_title"), self.t("err_no_clash"))
                return
            try:
                groups, files = load_clash_groups(d)
            except RuntimeError as e:
                if str(e) == "NO_PYYAML":
                    if not silent:
                        messagebox.showerror(self.t("err_title"), self.t("err_no_pyyaml"))
                    return
                if not silent:
                    messagebox.showerror(self.t("err_read_fail"), str(e))
                return
            except Exception as e:  # noqa
                if not silent:
                    messagebox.showerror(self.t("err_read_fail"), str(e))
                return
            if not groups:
                if not silent:
                    messagebox.showerror(self.t("err_title"), self.t("err_no_clash"))
                return
            self.groups, self.clash_files = groups, files
            self.cb["values"] = list(self.groups.values())
            keys = list(self.groups.keys())
            self.cb.current(keys.index(select_gid) if select_gid is not None and select_gid in keys else 0)
            if not self.v_mihomo.get().strip():
                self.v_mihomo.set(find_mihomo(d))
            self._set_info("info_loaded_clash", n=len(self.groups), path=d)
            return

        # v2rayN 模式
        d = self.v_dir.get().strip()
        db = find_db(d) if d else None
        if not db:
            if not silent:
                messagebox.showerror(self.t("err_title"), self.t("err_no_db"))
            return
        try:
            self.groups = load_groups(db, self.t("ungrouped"))
            self.clash_files = {}
        except Exception as e:  # noqa
            if not silent:
                messagebox.showerror(self.t("err_read_fail"), str(e))
            return
        self.cb["values"] = [f"{n}  [{i[:8]}]" if i else n for i, n in self.groups.items()]
        keys = list(self.groups.keys())
        self.cb.current(keys.index(select_gid) if select_gid is not None and select_gid in keys else 0)
        if not self.v_xray.get():
            self.v_xray.set(find_xray(d))
        if not self.v_sb.get():
            self.v_sb.set(find_singbox(d))
        self._set_info("info_loaded_v2", n=len(self.groups), path=db)

    def _gid(self):
        idx = self.cb.current()
        return list(self.groups.keys())[idx] if idx >= 0 else None

    def start(self):
        gid = self._gid()
        try:
            import socks  # noqa: F401
        except ImportError:
            messagebox.showerror(self.t("err_title"), self.t("err_no_socks"))
            return
        src = {"cf": self.v_cf.get(), "ipapi": self.v_ipapi.get(), "bl": self.v_bl.get()}
        if not any(src.values()):
            messagebox.showwarning(self.t("warn_title"), self.t("warn_no_src"))
            return
        if gid is None:
            messagebox.showwarning(self.t("warn_title"), self.t("warn_no_group"))
            return

        is_clash = self.v_mode.get() == "clash"
        if is_clash:
            yfile = self.clash_files.get(gid)
            if not (yfile and os.path.isfile(yfile)):
                messagebox.showerror(self.t("err_title"), self.t("err_no_clash"))
                return
            try:
                nodes = load_clash_nodes(yfile)
            except Exception as e:  # noqa
                messagebox.showerror(self.t("err_read_fail"), str(e))
                return
            if not nodes:
                messagebox.showinfo(self.t("warn_title"), self.t("warn_no_nodes"))
                return
            mihomo = self.v_mihomo.get().strip()
            if not (mihomo and os.path.isfile(mihomo)):
                messagebox.showwarning(self.t("warn_title"), self.t("warn_no_mihomo"))
                return
            cores = {"mihomo": mihomo}
        else:
            db = find_db(self.v_dir.get().strip())
            if not db:
                messagebox.showerror(self.t("err_title"), self.t("err_no_db"))
                return
            nodes = load_nodes(db, gid)
            if not nodes:
                messagebox.showinfo(self.t("warn_title"), self.t("warn_no_nodes"))
                return
            xray = self.v_xray.get().strip()
            sb = self.v_sb.get().strip()
            n_sb = sum(1 for n in nodes if n.get("ConfigType") in SINGBOX_TYPES)
            if n_sb < len(nodes) and not (xray and os.path.isfile(xray)):
                messagebox.showwarning(self.t("warn_title"), self.t("warn_no_xray"))
                return
            if n_sb and not (sb and os.path.isfile(sb)):
                if not messagebox.askyesno(self.t("ask_no_sb_title"),
                                           self.t("ask_no_sb_msg", n=n_sb)):
                    return
            cores = {"xray": xray, "singbox": sb}

        self.tv.delete(*self.tv.get_children())
        self.results = []
        self.stop_evt.clear()
        self.b_start.config(state="disabled")
        self.b_stop.config(state="normal")
        self.total, self.done = len(nodes), 0
        for i, n in enumerate(nodes, 1):
            self.tv.insert("", "end", iid=str(i), values=(
                i, n.get("Remarks") or "", f"{n.get('Address')}:{n.get('Port')}",
                "", "", "", "", "", self.t("st_queued")))
        dbg = os.path.abspath("debug") if self.v_debug.get() else None
        sp = {"on": self.v_speed.get(), "duration": self.v_dur.get()}
        self._run_src = dict(src)
        threading.Thread(target=self._run, args=(nodes, cores, dbg, sp, src, self.v_force.get()),
                         daemon=True).start()

    def _run(self, nodes, cores, dbg, sp, src, force):
        timeout = self.v_to.get()

        def job(i, n):
            ckey = self._cache_key(n)
            if not force:
                hit = self.cache_lookup(n, src, sp)
                if hit:
                    self.q.put(("result", i, (hit, ckey)))
                    return
            self.q.put(("status", i, "st_testing"))
            r = test_node(n, cores, timeout, self.stop_evt, dbg, sp, src, self.lang)
            self.q.put(("result", i, (r, ckey)))

        with ThreadPoolExecutor(max_workers=self.v_thr.get()) as ex:
            for i, n in enumerate(nodes, 1):
                ex.submit(job, i, n)
        self.q.put(("finish", 0, None))

    def stop(self):
        self.stop_evt.set()
        self._set_info("info_stopping")

    def _pump(self):
        try:
            while True:
                kind, i, data = self.q.get_nowait()
                if kind == "status":
                    self.tv.set(str(i), "status", self.t(data))
                elif kind == "result":
                    r, ckey = data
                    self.cache_store(r, ckey)
                    self.results.append((i, r))
                    for k in ("exit_ip", "ipapi", "bl_country", "bl_city", "status"):
                        self.tv.set(str(i), k, r[k])
                    self.tv.set(str(i), "speed", "" if r["speed"] is None else f"{r['speed']:.2f}")
                    self.done += 1
                    self._set_info("info_progress", done=self.done, total=self.total)
                elif kind == "finish":
                    self.b_start.config(state="normal")
                    self.b_stop.config(state="disabled")
                    self._set_info("info_done", done=self.done, total=self.total)
                    save_json(CACHE_FILE, self.cache)
                    if self.v_autosort.get():
                        self.sort_rows()
        except queue.Empty:
            pass
        self.after(100, self._pump)

    @staticmethod
    def _country(r):
        return (r.get("country") or "").strip()

    def sort_rows(self):
        """先按国家分组（未知国家放最后），组内按速度从快到慢；无速度的排在组内最后"""
        data = dict(self.results)
        items = [(iid, data.get(int(iid))) for iid in self.tv.get_children()]

        def key(it):
            r = it[1]
            c = self._country(r) if r else ""
            sp = r["speed"] if r and r["speed"] is not None else -1
            return (c == "", c.lower(), -sp)

        items.sort(key=key)
        prev, g = object(), -1
        for pos, (iid, r) in enumerate(items):
            c = self._country(r) if r else ""
            if c != prev:
                g, prev = g + 1, c
            self.tv.move(iid, "", pos)
            self.tv.item(iid, tags=("g%d" % (g % 2),))

    def export(self):
        if not self.results:
            messagebox.showinfo(self.t("warn_title"), self.t("warn_no_results"))
            return
        f = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not f:
            return
        with open(f, "w", newline="", encoding="utf-8-sig") as fp:
            w = csv.writer(fp)
            w.writerow([self.t(f"col_{k}") for k, _ in self.COLS])
            data = dict(self.results)
            for iid in self.tv.get_children():
                r = data.get(int(iid))
                if r:
                    w.writerow([iid, r["name"], r["addr"], r["exit_ip"], r["ipapi"],
                                r["bl_country"], r["bl_city"],
                                "" if r["speed"] is None else r["speed"], r["status"]])
        messagebox.showinfo(self.t("done_title"), self.t("info_exported", path=f))


if __name__ == "__main__":
    App().mainloop()
