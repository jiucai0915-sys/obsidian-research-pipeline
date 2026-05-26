#!/usr/bin/env python3
"""
飞书文档 → Obsidian 同步工具（浏览器直抓版）

Usage:
  python feishu_sync.py --login              # 首次登录飞书（只需一次）
  python feishu_sync.py <飞书文档链接>       # 导入单篇
  python feishu_sync.py <链接1> <链接2>     # 批量导入
"""

import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import re, json, time, logging
from datetime import datetime
from pathlib import Path

# ── 配置 ──────────────────────────────────────────────────────────────────────
SCRIPT_DIR      = Path(__file__).parent
FEISHU_AUTH     = SCRIPT_DIR / "feishu_browser_state.json"
VAULT_PATH      = Path(r"E:\obsidian\first\first")
PROXY_SERVER    = "http://127.0.0.1:7890"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("feishu")


# ═══════════════════════════════════════════════════════════════════════════════
# 浏览器工具
# ═══════════════════════════════════════════════════════════════════════════════

def _launch(playwright, headless=False):
    browser = playwright.chromium.launch(
        headless=headless,
        args=["--ignore-certificate-errors", "--disable-blink-features=AutomationControlled"],
    )
    ctx_kwargs = {"ignore_https_errors": True}
    if FEISHU_AUTH.exists():
        ctx_kwargs["storage_state"] = str(FEISHU_AUTH)
    context = browser.new_context(**ctx_kwargs)
    return browser, context


# ═══════════════════════════════════════════════════════════════════════════════
# 首次登录
# ═══════════════════════════════════════════════════════════════════════════════

def do_login():
    from playwright.sync_api import sync_playwright
    log.info("[登录] 打开飞书，请手动登录...")

    with sync_playwright() as p:
        browser, context = _launch(p, headless=False)
        page = context.new_page()
        page.goto("https://www.feishu.cn/", wait_until="networkidle", timeout=30000)

        print("\n" + "=" * 60)
        print("🔐 浏览器已打开飞书")
        print("请完成登录后，回到终端按 Enter")
        print("=" * 60)
        input("\n>>> 按 Enter 保存登录状态... ")

        context.storage_state(path=str(FEISHU_AUTH))
        log.info(f"[登录] ✅ 登录状态已保存")
        browser.close()


# ═══════════════════════════════════════════════════════════════════════════════
# 抓取飞书文档内容
# ═══════════════════════════════════════════════════════════════════════════════

def fetch_feishu_page(url: str) -> tuple:
    """用 Playwright 打开飞书页面，提取标题和正文。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, context = _launch(p, headless=True)  # 静默模式，不弹窗
        page = context.new_page()

        log.info(f"[飞书] 正在打开: {url}")
        page.goto(url, wait_until="networkidle", timeout=60000)
        time.sleep(3)  # 等待内容渲染

        # 检查是否需要登录
        if "login" in page.url or "passport" in page.url:
            browser.close()
            raise RuntimeError("飞书登录已失效，请运行: python feishu_sync.py --login")

        # 提取标题，清除飞书注入的不可见 Unicode 字符
        title = page.title()
        title = re.sub(r'\s*[-|]\s*飞书.*$', '', title).strip()
        # 去除零宽字符、不可见字符
        title = re.sub(r'[​-‏‪-‮⁠-⁯﻿­]', '', title)
        title = re.sub(r'[^\S\n]+', ' ', title).strip()
        if not title:
            title = f"飞书文档_{int(time.time())}"

        # 提取正文（飞书知识库/文档的主内容区域）
        content = page.evaluate("""
            () => {
                // 飞书文档内容选择器（按优先级尝试）
                const selectors = [
                    '[data-testid="document-content"]',
                    '.doc-content',
                    '.suite-markdown-container',
                    '.wiki-content',
                    '[class*="docContent"]',
                    '[class*="content-editable"]',
                    'article',
                    'main',
                ];
                for (const sel of selectors) {
                    const el = document.querySelector(sel);
                    if (el && el.innerText && el.innerText.trim().length > 100) {
                        return el.innerText.trim();
                    }
                }
                // 兜底：取页面最长文字块
                let best = { len: 0, text: '' };
                const skip = new Set(['SCRIPT','STYLE','NAV','HEADER','FOOTER','BUTTON']);
                const walk = (el) => {
                    if (skip.has(el.tagName)) return;
                    const t = (el.innerText || '').trim();
                    if (t.length > best.len) best = { len: t.length, text: t };
                    for (const c of el.children) walk(c);
                };
                walk(document.body);
                return best.text;
            }
        """)

        browser.close()

        if not content or len(content) < 50:
            raise RuntimeError("页面内容为空，可能需要登录或文档不可访问")

        log.info(f"[飞书] ✅ 抓取成功 | 标题: {title} | 字符数: {len(content)}")
        return title, content


# ═══════════════════════════════════════════════════════════════════════════════
# 写入 Obsidian
# ═══════════════════════════════════════════════════════════════════════════════

def write_to_obsidian(title: str, content: str, source_url: str) -> Path:
    if not VAULT_PATH.exists():
        raise FileNotFoundError(f"Obsidian Vault 不存在: {VAULT_PATH}")

    now = datetime.now()

    frontmatter = (
        f"---\n"
        f"title: \"{title}\"\n"
        f"date: {now.strftime('%Y-%m-%d')}\n"
        f"time: {now.strftime('%H:%M')}\n"
        f"tags: [\"飞书导入\", \"自动同步\"]\n"
        f"source: \"{source_url}\"\n"
        f"---\n\n"
    )

    body = (
        f"# {title}\n\n"
        f"> 从飞书导入 · {now.strftime('%Y-%m-%d %H:%M')}\n\n"
        f"---\n\n"
        f"{content}\n\n"
        f"---\n"
        f"*关联节点：[[飞书导入]] · [[{title[:20]}]]*\n"
    )

    safe_name = re.sub(r'[\\/:*?"<>|]', "_", title)
    filename = f"{now.strftime('%Y%m%d')}_{safe_name[:40]}_飞书.md"
    output_path = VAULT_PATH / filename
    output_path.write_text(frontmatter + body, encoding="utf-8")
    log.info(f"[Obsidian] ✅ 已写入: {output_path}")
    return output_path


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    args = sys.argv[1:]

    if not args:
        print(__doc__)
        return

    if "--login" in args:
        do_login()
        return

    # 检查登录状态
    if not FEISHU_AUTH.exists():
        print("\n⚠️  请先登录：python feishu_sync.py --login\n")
        return

    urls = [a for a in args if a.startswith("http")]
    if not urls:
        log.error("请提供飞书文档链接")
        return

    success, failed = 0, 0
    for url in urls:
        try:
            title, content = fetch_feishu_page(url)
            path = write_to_obsidian(title, content, url)
            print(f"✅ {title} → {path.name}")
            success += 1
        except Exception as e:
            log.error(f"❌ 导入失败 {url}: {e}")
            failed += 1

    print(f"\n完成：{success} 成功，{failed} 失败")
    if success:
        print("💡 在 Obsidian 中按 Ctrl+R 刷新即可看到新文件")


if __name__ == "__main__":
    main()
