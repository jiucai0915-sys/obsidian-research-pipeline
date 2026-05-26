#!/usr/bin/env python3
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
"""
Research Pipeline: Web Scraping → NotebookLM (Playwright) → Obsidian

Usage:
  python pipeline.py --login                         # 首次 Google 授权
  python pipeline.py "主题" https://url1 https://url2  # 抓取 URL 后分析
  python pipeline.py "主题" --local ./data_folder      # 读取本地文件后分析
  python pipeline.py "主题" --deliverable faq          # 指定产物类型

Deliverable types: briefing(默认) / faq / study_guide / timeline / toc

Dependencies:
  pip install playwright requests beautifulsoup4
  playwright install chromium
"""

import sys
import os
import ssl
import json
import logging
import time
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

# ── 网络配置（必须在所有网络库 import 之前） ──────────────────────────────────
os.environ["HTTP_PROXY"]  = "http://127.0.0.1:7890"
os.environ["HTTPS_PROXY"] = "http://127.0.0.1:7890"
os.environ["NO_PROXY"]    = "localhost,127.0.0.1"
os.environ["REQUESTS_CA_BUNDLE"] = ""
os.environ["CURL_CA_BUNDLE"]     = ""
ssl._create_default_https_context = ssl._create_unverified_context

try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except ImportError:
    pass

# ── 路径与常量 ────────────────────────────────────────────────────────────────
VAULT_PATH      = Path(r"E:\obsidian\first\first")
SCRIPT_DIR      = Path(__file__).parent
AUTH_STATE_FILE = SCRIPT_DIR / "google_auth_state.json"
DEBUG_DIR       = SCRIPT_DIR / "pipeline_debug"
NOTEBOOKLM_URL  = "https://notebooklm.google.com/"
PROXY_SERVER    = "http://127.0.0.1:7890"

DEBUG_DIR.mkdir(exist_ok=True)

# ── 日志 ──────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("pipeline")


# ═══════════════════════════════════════════════════════════════════════════════
# AUTH CHECK
# ═══════════════════════════════════════════════════════════════════════════════

def check_auth() -> bool:
    """检查 Google 登录状态文件是否存在，未授权时输出引导步骤。"""
    if AUTH_STATE_FILE.exists():
        log.info("✅ 检测到 Google 登录状态，跳过登录步骤")
        return True

    print("\n" + "=" * 60)
    print("⚠️  首次运行：尚未完成 Google 授权")
    print("=" * 60)
    print("\n请先执行以下命令完成一次性登录：\n")
    print("    python pipeline.py --login\n")
    print("操作步骤：")
    print("  1. 浏览器自动打开 NotebookLM 页面")
    print("  2. 手动完成 Google 账号登录（支持二步验证）")
    print("  3. 确认看到 NotebookLM 主页后，回到终端按 Enter")
    print("  4. 登录状态保存后，后续运行无需再次登录")
    print("=" * 60 + "\n")
    return False


# ═══════════════════════════════════════════════════════════════════════════════
# MODULE A：COLLECTOR（采集器）
# ═══════════════════════════════════════════════════════════════════════════════

class Collector:
    """支持 URL 批量抓取和本地文件夹读取，任意单条失败不中止整体。"""

    _HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }

    def fetch_url(self, url: str) -> str:
        import requests
        from bs4 import BeautifulSoup

        log.info(f"[采集器] 抓取: {url}")

        # 微信公众号 / 需要真实浏览器的域名，用 Playwright 抓
        playwright_domains = ["mp.weixin.qq.com", "weixin.qq.com"]
        if any(d in url for d in playwright_domains):
            log.info(f"[采集器] 检测到微信链接，切换 Playwright 浏览器抓取...")
            text = self._fetch_with_playwright(url)
            if text and len(text) > 200:
                log.info(f"[采集器] ✅ Playwright 抓取成功，字符数: {len(text)}")
                return text
            log.warning("[采集器] Playwright 抓取内容过少，尝试 requests 兜底...")

        try:
            resp = requests.get(
                url,
                headers=self._HEADERS,
                timeout=30,
                verify=False,
                proxies={"http": PROXY_SERVER, "https": PROXY_SERVER},
            )
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")

            # Wikipedia 专用提取：只取主体内容，丢掉目录/参考/分类
            if "wikipedia.org" in url:
                text = self._extract_wikipedia(soup)
                log.info(f"[采集器] ✅ Wikipedia 提取成功，字符数: {len(text)}")
                return text

            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()
            text = soup.get_text(separator="\n", strip=True)
            log.info(f"[采集器] ✅ 成功，字符数: {len(text)}")
            return text
        except Exception as e:
            log.error(f"[采集器] ❌ 失败 {url}: {e}")
            return ""

    @staticmethod
    def _extract_wikipedia(soup) -> str:
        """Wikipedia 专用：只提取正文段落，去掉目录/参考文献/分类/外部链接。"""
        from bs4 import BeautifulSoup

        content = soup.find(id="mw-content-text") or soup.find(class_="mw-parser-output")
        if not content:
            return soup.get_text(separator="\n", strip=True)

        # 删除不需要的区块
        for remove_id in ["toc", "catlinks", "mw-navigation", "mw-head", "mw-sidebar"]:
            el = content.find(id=remove_id)
            if el:
                el.decompose()

        # 删除"参见"/"外部链接"/"参考文献"及之后的所有内容
        stop_headings = {"参见", "参考文献", "外部链接", "注释", "脚注",
                         "See also", "References", "External links", "Notes", "Further reading"}
        found_stop = False
        for tag in content.find_all(["h2", "h3"]):
            heading_text = tag.get_text(strip=True).replace("[edit]", "").strip()
            if heading_text in stop_headings:
                found_stop = True
            if found_stop:
                tag.decompose()

        # 删除 infobox、导航框等
        for cls in ["infobox", "navbox", "sidebar", "reflist", "references",
                    "mw-references-wrap", "thumb", "gallery"]:
            for el in content.find_all(class_=cls):
                el.decompose()

        # 只取段落和标题文字
        lines = []
        for tag in content.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote"]):
            text = tag.get_text(separator=" ", strip=True)
            if text and len(text) > 20:
                lines.append(text)

        return "\n".join(lines)

    def _fetch_with_playwright(self, url: str) -> str:
        """用 Playwright 模拟真实浏览器抓取页面正文。"""
        try:
            from playwright.sync_api import sync_playwright
            from bs4 import BeautifulSoup

            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    proxy={"server": PROXY_SERVER},
                    args=["--ignore-certificate-errors",
                          "--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(
                    user_agent=self._HEADERS["User-Agent"],
                    ignore_https_errors=True,
                )
                page = context.new_page()
                page.goto(url, wait_until="networkidle", timeout=30000)
                import time as _time
                _time.sleep(2)

                html = page.content()
                browser.close()

            soup = BeautifulSoup(html, "html.parser")
            # 微信文章正文主要在 #js_content
            content_el = soup.find(id="js_content") or soup.find(class_="rich_media_content")
            if content_el:
                return content_el.get_text(separator="\n", strip=True)
            # 兜底：整页去噪
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()
            return soup.get_text(separator="\n", strip=True)
        except Exception as e:
            log.error(f"[采集器] Playwright 抓取失败: {e}")
            return ""

    def extract_title(self, url: str) -> str:
        """从网页 <title> 标签自动提取主题名。"""
        import requests
        from bs4 import BeautifulSoup
        try:
            resp = requests.get(
                url, headers=self._HEADERS, timeout=15,
                verify=False, proxies={"http": PROXY_SERVER, "https": PROXY_SERVER},
            )
            soup = BeautifulSoup(resp.text, "html.parser")
            title = soup.find("title")
            if title and title.text.strip():
                # 清理常见后缀（如 " - 知乎"、" | 36kr"）
                raw = title.text.strip()
                raw = re.split(r'[|\-_—–]', raw)[0].strip()
                raw = raw[:40]  # 最多40字
                log.info(f"[采集器] 自动提取标题: {raw}")
                return raw
        except Exception:
            pass
        # 兜底：用域名作标题
        from urllib.parse import urlparse
        return urlparse(url).netloc

    def fetch_urls(self, urls: list) -> str:
        results = []
        for url in urls:
            text = self.fetch_url(url)
            if text:
                results.append(f"=== 来源: {url} ===\n{text}")
        if not results:
            raise RuntimeError("所有 URL 均抓取失败，无可用内容")
        log.info(f"[采集器] 共成功抓取 {len(results)}/{len(urls)} 个 URL")
        return "\n\n".join(results)

    def read_local_folder(self, folder: str) -> str:
        folder_path = Path(folder)
        if not folder_path.exists():
            raise FileNotFoundError(f"文件夹不存在: {folder}")

        results = []
        for ext in ("*.txt", "*.md", "*.html"):
            for f in sorted(folder_path.glob(ext)):
                log.info(f"[采集器] 读取: {f.name}")
                try:
                    text = f.read_text(encoding="utf-8", errors="ignore")
                    results.append(f"=== 文件: {f.name} ===\n{text}")
                except Exception as e:
                    log.error(f"[采集器] ❌ 读取失败 {f.name}: {e}")

        if not results:
            raise RuntimeError(f"文件夹 {folder} 中无可读文件（支持 .txt/.md/.html）")
        log.info(f"[采集器] 共读取 {len(results)} 个文件")
        return "\n\n".join(results)


# ═══════════════════════════════════════════════════════════════════════════════
# MODULE B：NOTEBOOKLM BROWSER（Playwright 自动化）
# ═══════════════════════════════════════════════════════════════════════════════

class NotebookLMBrowser:
    """通过 Playwright 全自动操控 NotebookLM 浏览器界面。"""

    def __init__(self):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError:
            print("\n❌ 未安装 Playwright，请执行：")
            print("    pip install playwright")
            print("    playwright install chromium\n")
            sys.exit(1)

    # ── 内部工具 ──────────────────────────────────────────────────────────────

    def _launch(self, playwright, headless: bool = False):
        browser = playwright.chromium.launch(
            headless=headless,
            proxy={"server": PROXY_SERVER},
            args=[
                "--ignore-certificate-errors",
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )
        ctx_kwargs: dict = {"ignore_https_errors": True}
        if AUTH_STATE_FILE.exists():
            ctx_kwargs["storage_state"] = str(AUTH_STATE_FILE)
        context = browser.new_context(**ctx_kwargs)
        return browser, context

    def _screenshot(self, page, name: str):
        path = DEBUG_DIR / f"{name}_{int(time.time())}.png"
        try:
            page.screenshot(path=str(path))
            log.info(f"[Debug] 截图已保存: {path}")
        except Exception:
            pass

    def _try_click(self, page, selectors: list, step_name: str, timeout: int = 6000) -> bool:
        """依次尝试多个选择器，成功点击返回 True。"""
        from playwright.sync_api import TimeoutError as PwTimeout

        for sel in selectors:
            try:
                page.click(sel, timeout=timeout)
                log.info(f"[NotebookLM] ✅ {step_name}: {sel}")
                return True
            except PwTimeout:
                continue
        self._screenshot(page, f"fail_{step_name}")
        log.error(f"[NotebookLM] ❌ {step_name} 失败，已保存截图至 pipeline_debug/")
        return False

    # ── 首次登录 ──────────────────────────────────────────────────────────────

    def do_login(self):
        """打开浏览器，等待用户手动登录，保存 session 状态。"""
        from playwright.sync_api import sync_playwright

        log.info("[登录] 打开浏览器，请手动完成 Google 登录...")
        with sync_playwright() as p:
            browser, context = self._launch(p, headless=False)
            page = context.new_page()
            page.goto(NOTEBOOKLM_URL, wait_until="networkidle", timeout=60000)

            print("\n" + "=" * 60)
            print("🌐 浏览器已打开 NotebookLM")
            print("请在浏览器中完成 Google 账号登录...")
            print("登录成功并看到 NotebookLM 主页后，回到此终端按 Enter")
            print("=" * 60)
            input("\n>>> 按 Enter 保存登录状态并退出... ")

            context.storage_state(path=str(AUTH_STATE_FILE))
            log.info(f"[登录] ✅ 状态已保存: {AUTH_STATE_FILE}")
            browser.close()

    # ── 核心流程 ──────────────────────────────────────────────────────────────

    def create_and_analyze(self, title: str, content: str, deliverable: str = "briefing", source_url: str = "") -> str:
        """
        完整 NotebookLM 流程：
        1. 打开主页 → 2. 新建笔记本 → 3. 上传文本来源
        → 4. 等待索引 → 5. 生成产物 → 6. 提取结果
        """
        from playwright.sync_api import sync_playwright

        log.info(f"[NotebookLM] 开始自动化，主题: {title}")

        with sync_playwright() as p:
            browser, context = self._launch(p, headless=False)
            page = context.new_page()

            try:
                # Step 1: 打开主页
                log.info("[NotebookLM] 打开主页...")
                page.goto(NOTEBOOKLM_URL, wait_until="networkidle", timeout=60000)

                if "accounts.google.com" in page.url or "signin" in page.url.lower():
                    raise RuntimeError(
                        "Google 登录已失效，请运行: python pipeline.py --login"
                    )

                time.sleep(2)

                # Step 2: 新建笔记本
                log.info("[NotebookLM] 新建笔记本...")
                ok = self._try_click(page, [
                    "button:has-text('New notebook')",
                    "button:has-text('新建笔记本')",
                    "[aria-label='New notebook']",
                    "[aria-label='新建笔记本']",
                    "button[mat-raised-button]:has-text('New')",
                    ".new-notebook-button",
                ], "新建笔记本")

                if not ok:
                    raise RuntimeError("无法点击新建笔记本按钮，请检查 pipeline_debug/ 截图")

                time.sleep(2)
                self._screenshot(page, "after_create_click")

                # Step 3: 填写笔记本标题（如果有弹出框）
                title_input = page.query_selector(
                    "input[placeholder*='title' i], input[placeholder*='标题'], "
                    "input[aria-label*='title' i], input[aria-label*='标题']"
                )
                if title_input:
                    title_input.fill(title[:100])
                    page.keyboard.press("Enter")
                    log.info(f"[NotebookLM] 笔记本标题: {title}")
                    time.sleep(2)

                # Step 4: 添加来源策略
                # 需要文件上传的域名（NotebookLM 无法直接抓取）
                upload_domains = ["mp.weixin.qq.com", "weixin.qq.com",
                                  "v.douyin.com", "douyin.com"]
                need_upload = source_url and any(d in source_url for d in upload_domains)

                if need_upload and len(content) > 300:
                    # 微信/抖音等：用 Playwright 已爬到正文，文件上传
                    log.info(f"[NotebookLM] 上传文件来源（{len(content)} 字符）...")
                    self._add_text_source(page, content[:400000], title)
                elif source_url:
                    # 其他公开网页（Wikipedia/YouTube/36kr 等）：让 NotebookLM 自己抓 URL
                    log.info(f"[NotebookLM] 使用 URL 来源: {source_url}")
                    self._add_url_source(page, source_url)
                else:
                    # 无 URL（本地文件）：文件上传
                    log.info(f"[NotebookLM] 上传文件来源（{len(content)} 字符）...")
                    self._add_text_source(page, content[:400000], title)

                # Step 5: 等待 NotebookLM 索引
                log.info("[NotebookLM] 等待 AI 索引资料（约 15-30 秒）...")
                self._wait_for_indexing(page, timeout=90)

                # Step 6: 生成产物
                log.info(f"[NotebookLM] 生成产物: {deliverable}")
                result = self._generate_deliverable(page, deliverable)

                return result

            finally:
                browser.close()

    # ── 添加 URL 来源（最稳定，让 NotebookLM 自己抓取）─────────────────────────

    def _add_url_source(self, page, url: str):
        """直接提交 URL，让 NotebookLM 自行抓取索引。"""
        # 对话框已自动打开，点击"网站"选项
        ok = self._try_click(page, [
            "button:has-text('网站')",
            "button:has-text('Website')",
            "[aria-label='网站']",
            "[aria-label='Website']",
        ], "选择网站来源")
        if not ok:
            raise RuntimeError("无法选择网站来源选项")

        time.sleep(1)
        self._screenshot(page, "url_input_dialog")

        # 填写 URL
        url_input = page.query_selector(
            "textarea[placeholder*='链接'], textarea[placeholder*='URL' i], "
            "textarea[placeholder*='网址'], textarea[placeholder*='paste' i], "
            "input[placeholder*='URL' i], input[placeholder*='网址'], input[type='url']"
        )
        if not url_input:
            time.sleep(2)
            url_input = page.query_selector("textarea, input[type='text']")

        if not url_input:
            self._screenshot(page, "no_url_input")
            raise RuntimeError("找不到 URL 输入框")

        url_input.fill(url)
        log.info(f"[NotebookLM] ✅ 填入 URL: {url}")
        time.sleep(0.5)

        # 提交
        clicked = page.evaluate("""
            () => {
                const labels = ['插入', 'Insert', '添加', 'Add'];
                const btns = Array.from(document.querySelectorAll('button'));
                for (const label of labels) {
                    const btn = btns.find(b => b.textContent.trim() === label);
                    if (btn && !btn.disabled) { btn.click(); return label; }
                }
                return null;
            }
        """)
        if clicked:
            log.info(f"[NotebookLM] ✅ URL 来源已提交")
        else:
            page.keyboard.press("Enter")
            log.info("[NotebookLM] 用 Enter 提交 URL")

        time.sleep(3)

    # ── 添加文本来源 ──────────────────────────────────────────────────────────

    def _add_text_source(self, page, content: str, source_name: str):
        """将文本保存为临时 TXT 文件，通过"上传文件"方式添加到 NotebookLM（最可靠）。"""
        import tempfile, os

        # 先检查来源对话框是否已自动打开
        already_open = False
        for sel in ["button:has-text('上传文件')", "button:has-text('Upload file')",
                    "button:has-text('复制的文字')", "button:has-text('Copied text')"]:
            try:
                if page.is_visible(sel, timeout=3000):
                    log.info("[NotebookLM] 检测到来源对话框已自动打开")
                    already_open = True
                    break
            except Exception:
                continue

        if not already_open:
            ok = self._try_click(page, [
                "button:has-text('添加来源')", "button:has-text('Add source')",
                "[aria-label='添加来源']", "[aria-label='Add source']",
            ], "添加来源")
            if not ok:
                raise RuntimeError("无法点击添加来源按钮")
            time.sleep(1.5)

        self._screenshot(page, "source_dialog_opened")

        # 将内容写入临时 TXT 文件
        tmp_path = str(DEBUG_DIR / "temp_source.txt")
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(f"{source_name}\n\n{content}")
        log.info(f"[NotebookLM] 临时文件已保存: {tmp_path}（{len(content)} 字符）")

        # 点击"上传文件"按钮，等待文件选择器弹出
        with page.expect_file_chooser(timeout=10000) as fc_info:
            ok = self._try_click(page, [
                "button:has-text('上传文件')",
                "button:has-text('Upload file')",
                "button:has-text('Upload')",
                "[aria-label='上传文件']",
                "[aria-label='Upload file']",
            ], "上传文件", timeout=8000)
            if not ok:
                # 兜底：找文件 input
                file_input = page.query_selector("input[type='file']")
                if file_input:
                    file_input.set_input_files(tmp_path)
                    log.info("[NotebookLM] ✅ 通过 input[type=file] 上传文件")
                    time.sleep(10)
                    self._screenshot(page, "source_submitted")
                    return
                raise RuntimeError("无法点击上传文件按钮")

        fc_info.value.set_files(tmp_path)
        log.info(f"[NotebookLM] ✅ 文件已上传: {os.path.basename(tmp_path)}")

        # 等待上传处理完成（对话框关闭 或 来源数增加）
        for i in range(30):
            time.sleep(2)
            source_count = page.evaluate("""
                () => {
                    const m = document.body.innerText.match(/(\\d+)\\s*个来源/);
                    return m ? parseInt(m[1]) : 0;
                }
            """)
            dialog = page.query_selector("[role='dialog'], mat-dialog-container")
            if source_count > 0 or not dialog:
                log.info(f"[NotebookLM] ✅ 文件上传成功（{(i+1)*2}s，来源数: {source_count}）")
                break
            if (i + 1) % 5 == 0:
                log.info(f"[NotebookLM] 等待上传... {(i+1)*2}s")
        else:
            log.warning("[NotebookLM] 上传等待超时")

        self._screenshot(page, "source_submitted")

    # ── 等待索引完成 ──────────────────────────────────────────────────────────

    def _wait_for_indexing(self, page, timeout: int = 90):
        """等待来源索引完成：来源数量 > 0 且无 spinner。"""
        log.info("[NotebookLM] 等待来源索引...")
        for i in range(timeout // 3):
            time.sleep(3)
            # 检查来源数量是否已 > 0
            source_count = page.evaluate("""
                () => {
                    const text = document.body.innerText;
                    const m = text.match(/(\\d+)\\s*个来源/);
                    return m ? parseInt(m[1]) : 0;
                }
            """)
            spinner = page.query_selector("mat-spinner, [aria-label='Loading']")
            if source_count > 0 and not spinner:
                log.info(f"[NotebookLM] ✅ 索引完成（{(i+1)*3}秒，来源数: {source_count}）")
                return
            if (i + 1) % 3 == 0:
                log.info(f"[NotebookLM] 等待索引... {(i+1)*3}s，来源数: {source_count}")
        log.warning("[NotebookLM] 索引等待超时，继续执行")

    # ── 生成产物（聊天方式，提取最可靠）────────────────────────────────────────

    def _generate_deliverable(self, page, deliverable: str) -> str:
        """通过聊天界面提问，比 Studio 按钮更稳定，内容更完整。"""
        prompt_map = {
            "briefing": (
                "请基于来源内容，生成一份全面详细的研究简报，包含以下部分：\n"
                "1. 【核心主题】主题背景与核心价值\n"
                "2. 【主要观点】至少列出6个关键论点或信息点，每点展开说明\n"
                "3. 【重要数据与引述】原文中的关键数字、事实、名言\n"
                "4. 【结论与启示】总结性洞察\n"
                "请用中文详细回答，内容要丰富具体。"
            ),
            "faq": (
                "请基于来源内容，生成10个最重要的问题并给出详细解答，"
                "格式：Q1: 问题\nA1: 详细回答\n..."
            ),
            "study_guide": (
                "请基于来源内容，生成完整学习指南，包含：核心概念解释、"
                "重点知识摘要、关键术语表、学习建议。"
            ),
            "timeline": (
                "请基于来源内容，按时间顺序梳理所有关键事件、节点和里程碑，"
                "格式：年份/时间 - 事件描述"
            ),
            "toc": (
                "请基于来源内容，生成结构化目录，反映内容的层级关系，"
                "并对每个章节给出简要说明。"
            ),
        }
        question = prompt_map.get(deliverable, prompt_map["briefing"])

        log.info("[NotebookLM] 通过聊天发送分析请求...")
        time.sleep(2)  # 等待页面稳定

        # 用 JS 注入问题到聊天框（绕过 Angular 事件拦截）
        filled = page.evaluate("""
            (question) => {
                const selectors = [
                    'textarea[placeholder*="Ask"]',
                    'textarea[placeholder*="提问"]',
                    'textarea[placeholder*="消息"]',
                    'textarea[placeholder*="Message"]',
                    'div[contenteditable="true"]',
                ];
                for (const sel of selectors) {
                    const el = document.querySelector(sel);
                    if (!el) continue;
                    el.focus();
                    if (el.tagName === 'TEXTAREA') {
                        const nativeSet = Object.getOwnPropertyDescriptor(
                            window.HTMLTextAreaElement.prototype, 'value').set;
                        nativeSet.call(el, question);
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                    } else {
                        // contenteditable
                        el.textContent = question;
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                    }
                    return el.tagName + ':' + (el.value || el.textContent).length;
                }
                return null;
            }
        """, question)

        if not filled:
            self._screenshot(page, "no_chat_input")
            log.error("[NotebookLM] 找不到聊天输入框")
            return "[找不到聊天输入框，请查看 pipeline_debug/ 截图手动操作]"

        log.info(f"[NotebookLM] ✅ 问题已填入 ({filled})")
        time.sleep(1)

        # 点击发送按钮或按 Enter
        sent = page.evaluate("""
            () => {
                // 找发送按钮
                const btns = Array.from(document.querySelectorAll('button'));
                const sendBtn = btns.find(b => {
                    const label = (b.getAttribute('aria-label') || '').toLowerCase();
                    const text = (b.textContent || '').trim().toLowerCase();
                    return label.includes('send') || label.includes('发送') ||
                           label.includes('submit') || text === '发送';
                });
                if (sendBtn && !sendBtn.disabled) { sendBtn.click(); return 'button'; }
                return null;
            }
        """)
        if not sent:
            page.keyboard.press("Enter")
            log.info("[NotebookLM] 用 Enter 发送问题")
        else:
            log.info(f"[NotebookLM] ✅ 点击发送按钮")

        # 等待 AI 回复生成完成（最多 150 秒）
        # 策略：连续两次检测到页面文字长度不变（且 > 上次），认为生成完成
        log.info("[NotebookLM] 等待 AI 生成回复（最多 150 秒）...")
        last_len = 0
        stable_count = 0
        for i in range(50):
            time.sleep(3)
            cur_len = page.evaluate("() => document.body.innerText.length")

            if cur_len > last_len:
                stable_count = 0          # 还在增长，重置计数
            else:
                stable_count += 1         # 长度不再增长
                if stable_count >= 3 and i >= 4:  # 连续 9 秒不变 且至少等了 12 秒
                    log.info(f"[NotebookLM] ✅ 内容稳定，生成完成（{(i+1)*3}s，{cur_len} 字符）")
                    break
            last_len = cur_len

            if (i + 1) % 5 == 0:
                log.info(f"[NotebookLM] 等待回复... {(i+1)*3}s，页面字符数: {cur_len}")

        time.sleep(3)
        self._screenshot(page, "after_generate")
        return self._extract_chat_response(page)

    def _extract_chat_response(self, page) -> str:
        """从聊天界面精准提取最后一条 AI 回复。"""
        self._screenshot(page, "before_extract")
        log.info("[NotebookLM] 提取 AI 回复内容...")

        # 策略1：找聊天回复气泡（各种框架的可能类名）
        result = page.evaluate("""
            () => {
                const candidates = [
                    // 最后一条 AI 回复
                    '[data-response]',
                    '[class*="model-response"]',
                    '[class*="response-text"]',
                    '[class*="ai-response"]',
                    '[class*="chat-response"]',
                    '[class*="message-bubble"]',
                    '[class*="message-content"]',
                    '[class*="answer-content"]',
                    // NotebookLM 特有
                    'response-text',
                    'message-text',
                    '[role="region"][aria-label*="response" i]',
                ];
                for (const sel of candidates) {
                    const els = document.querySelectorAll(sel);
                    if (els.length === 0) continue;
                    const last = els[els.length - 1];
                    const text = (last.innerText || '').trim();
                    if (text.length > 150) return {via: sel, text};
                }
                return null;
            }
        """)

        if result and len(result.get('text', '')) > 150:
            log.info(f"[NotebookLM] ✅ 精准提取成功 via {result['via']}，长度: {len(result['text'])}")
            return self._clean_text(result['text'])

        # 策略2：找所有对话轮次，取最后一轮中最长的块
        result = page.evaluate("""
            () => {
                // 查找对话消息列表中的最后几个元素
                const msgContainers = [
                    '[class*="conversation"]',
                    '[class*="chat-list"]',
                    '[class*="message-list"]',
                    '[class*="turn"]',
                    'ul[class*="message"]',
                ];
                for (const sel of msgContainers) {
                    const container = document.querySelector(sel);
                    if (!container) continue;
                    const items = container.children;
                    if (items.length === 0) continue;
                    // 取最后一个子元素（AI 最新回复）
                    const last = items[items.length - 1];
                    const text = (last.innerText || '').trim();
                    if (text.length > 150) return {via: sel + ':last', text};
                }
                return null;
            }
        """)

        if result and len(result.get('text', '')) > 150:
            log.info(f"[NotebookLM] ✅ 对话提取成功 via {result['via']}，长度: {len(result['text'])}")
            return self._clean_text(result['text'])

        # 策略3：找页面上最长的连续文本块（排除导航/按钮区）
        result = page.evaluate("""
            () => {
                const skip = new Set(['SCRIPT','STYLE','NAV','HEADER','FOOTER','BUTTON','INPUT','TEXTAREA','SVG']);
                let best = {len: 0, text: ''};
                const walk = (el, depth) => {
                    if (depth > 15) return;
                    if (skip.has(el.tagName)) return;
                    // 只看叶节点或者小容器
                    const childCount = el.children.length;
                    if (childCount === 0 || childCount <= 5) {
                        const text = (el.innerText || '').trim();
                        if (text.length > best.len && text.length < 50000) {
                            best = {len: text.length, text};
                        }
                    }
                    for (const c of el.children) walk(c, depth + 1);
                };
                walk(document.body, 0);
                return best.len > 150 ? {via: 'longest-block', text: best.text} : null;
            }
        """)

        if result and len(result.get('text', '')) > 150:
            cleaned = self._clean_text(result['text'])
            if len(cleaned) > 150:
                log.info(f"[NotebookLM] ✅ 最长块提取，长度: {len(cleaned)}")
                return cleaned

        self._screenshot(page, "extract_failed")
        log.error("[NotebookLM] ❌ 提取失败，请查看 pipeline_debug/ 截图")
        return "[内容提取失败，请查看 pipeline_debug/ 截图，手动复制 NotebookLM 结果]"

    def _extract_text(self, page) -> str:
        """
        从 NotebookLM 页面提取分析结果文本。
        优先找聊天回复区域，过滤 UI 碎片噪音。
        """
        self._screenshot(page, "before_extract")

        # 策略1：精准定位聊天回复内容（NotebookLM 的 AI 回复区）
        result = page.evaluate("""
            () => {
                // NotebookLM 聊天回复的候选选择器
                const candidates = [
                    // 聊天消息容器
                    '[data-response]',
                    '[class*="response-text"]',
                    '[class*="message-bubble"]',
                    '[class*="chat-message"]',
                    '[class*="model-response"]',
                    '[class*="answer"]',
                    // Studio 产物容器
                    '[class*="guide"]',
                    '[class*="briefing"]',
                    '[class*="deliverable"]',
                    'article',
                ];
                for (const sel of candidates) {
                    const els = document.querySelectorAll(sel);
                    // 取最后一个（最新的回复）
                    const el = els[els.length - 1];
                    if (el) {
                        const t = (el.innerText || '').trim();
                        if (t.length > 200) return t;
                    }
                }
                return null;
            }
        """)

        if result and len(result) > 200:
            log.info(f"[NotebookLM] ✅ 精准提取成功，长度: {len(result)} 字符")
            return self._clean_text(result)

        # 策略2：取所有段落文字，过滤短碎片
        result = page.evaluate("""
            () => {
                const skip = new Set(['SCRIPT','STYLE','NAV','HEADER','FOOTER',
                                      'BUTTON','INPUT','TEXTAREA','SVG']);
                const lines = [];
                const walk = (el) => {
                    if (skip.has(el.tagName)) return;
                    // 只收集叶子节点的文字
                    if (el.children.length === 0) {
                        const t = (el.innerText || el.textContent || '').trim();
                        if (t.length > 20) lines.push(t);  // 过滤极短碎片
                    }
                    for (const c of el.children) walk(c);
                };
                walk(document.body);
                return lines.join('\\n');
            }
        """)

        if result:
            cleaned = self._clean_text(result)
            if len(cleaned) > 200:
                log.info(f"[NotebookLM] ✅ 段落提取成功，长度: {len(cleaned)} 字符")
                return cleaned

        self._screenshot(page, "extract_failed")
        log.error("[NotebookLM] ❌ 提取失败，请查看 pipeline_debug/ 截图")
        return "[内容提取失败，请查看 pipeline_debug/ 截图，手动复制 NotebookLM 结果]"

    @staticmethod
    def _clean_text(text: str) -> str:
        """清理提取文字：去除 UI 按钮碎片、重复空行等噪音。"""
        import re
        # 常见 NotebookLM UI 关键词黑名单（英文按钮/图标名）
        ui_words = {
            'add','share','settings','copy','close','more','docs','search',
            'language','photo','spark','quiz','pin','keep','pro','studio',
            'trending up','arrow forward','arrow back','arrow down',
            'dock to right','dock to left','chevron forward',
            'keyboard arrow down','keyboard arrow up',
            'thumb up','thumb down','auto tab group','cards star',
            'stacked bar chart','table view','flowchart','subscriptions',
            'edit fix auto','audio magic eraser','gif creator',
            'landscape 2','sticky note 2','insert','close',
        }
        lines = text.split('\n')
        cleaned = []
        for line in lines:
            stripped = line.strip()
            # 跳过空行（先保留，后面合并多余空行）
            if not stripped:
                cleaned.append('')
                continue
            # 跳过纯 UI 碎片（在黑名单中，或全是英文且极短）
            if stripped.lower() in ui_words:
                continue
            if len(stripped) <= 3:
                continue
            cleaned.append(stripped)

        # 合并连续多个空行为一个
        result_lines = []
        prev_empty = False
        for line in cleaned:
            if line == '':
                if not prev_empty:
                    result_lines.append('')
                prev_empty = True
            else:
                result_lines.append(line)
                prev_empty = False

        return '\n'.join(result_lines).strip()


# ═══════════════════════════════════════════════════════════════════════════════
# MODULE C：OBSIDIAN WRITER（Obsidian 适配器）
# ═══════════════════════════════════════════════════════════════════════════════

class ObsidianWriter:
    """将分析结果写入 Obsidian Vault，自动添加 frontmatter 和双向链接。"""

    # 高价值双链关键词（会被自动套上 [[]] ）
    WIKILINK_KEYWORDS = [
        "Claude", "GPT", "Gemini", "OpenAI", "Anthropic", "Google",
        "LLM", "RAG", "Agent", "NotebookLM", "Obsidian",
        "AI", "机器学习", "深度学习", "大模型", "知识图谱",
    ]

    def write(
        self,
        topic: str,
        content: str,
        tags: Optional[list] = None,
        source_urls: Optional[list] = None,
    ) -> Path:
        if not VAULT_PATH.exists():
            raise FileNotFoundError(f"Obsidian Vault 路径不存在: {VAULT_PATH}")

        tags = tags or ["研究报告", "自动生成"]
        source_urls = source_urls or []
        now = datetime.now()

        content_with_links = self._inject_wikilinks(content, topic)
        frontmatter = self._build_frontmatter(topic, tags, source_urls, now)
        body = self._build_body(topic, content_with_links, source_urls, now)

        safe_name = re.sub(r'[\\/:*?"<>|]', "_", topic)
        filename = f"{now.strftime('%Y%m%d')}_{safe_name}_研究报告.md"
        output_path = VAULT_PATH / filename

        output_path.write_text(frontmatter + body, encoding="utf-8")
        log.info(f"[Obsidian] ✅ 已写入: {output_path}")
        return output_path

    def _build_frontmatter(self, topic: str, tags: list, urls: list, now: datetime) -> str:
        tag_str = ", ".join(f'"{t}"' for t in tags)
        return (
            f"---\n"
            f"title: \"{topic} 研究报告\"\n"
            f"date: {now.strftime('%Y-%m-%d')}\n"
            f"time: {now.strftime('%H:%M')}\n"
            f"tags: [{tag_str}]\n"
            f"sources: {json.dumps(urls, ensure_ascii=False)}\n"
            f"generated_by: NotebookLM + pipeline.py\n"
            f"topic: \"{topic}\"\n"
            f"---\n\n"
        )

    def _build_body(self, topic: str, content: str, urls: list, now: datetime) -> str:
        lines = [
            f"# {topic} 深度研究报告",
            "",
            f"> 由 [[pipeline.py]] 自动生成 · {now.strftime('%Y-%m-%d %H:%M')}",
            "",
        ]

        if urls:
            lines += ["## 📥 数据来源", ""]
            for url in urls:
                lines.append(f"- {url}")
            lines.append("")

        lines += [
            "## 🧠 NotebookLM 分析结果",
            "",
            content,
            "",
            "---",
            f"*关联节点：[[研究索引]] · [[{topic}]] · [[自动化工作流]]*",
        ]

        return "\n".join(lines)

    def _inject_wikilinks(self, text: str, topic: str) -> str:
        """对高价值关键词注入 Obsidian 双向链接，每词最多链接 3 次。"""
        result = text
        keywords = self.WIKILINK_KEYWORDS + [topic]
        for kw in keywords:
            # 跳过已经是双链的词
            pattern = rf'(?<!\[)\b{re.escape(kw)}\b(?!\])'
            result = re.sub(pattern, f"[[{kw}]]", result, count=3)
        return result


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN ORCHESTRATOR
# ═══════════════════════════════════════════════════════════════════════════════

def parse_args(args: list) -> dict:
    result = {
        "topic": None,
        "urls": [],
        "local_folder": None,
        "deliverable": "briefing",
        "login": False,
    }
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--login":
            result["login"] = True
        elif arg == "--local" and i + 1 < len(args):
            result["local_folder"] = args[i + 1]
            i += 1
        elif arg == "--deliverable" and i + 1 < len(args):
            result["deliverable"] = args[i + 1]
            i += 1
        elif arg.startswith("http"):
            result["urls"].append(arg)
        elif result["topic"] is None and not arg.startswith("--"):
            result["topic"] = arg
        i += 1
    return result


def main():
    raw_args = sys.argv[1:]

    if not raw_args:
        print(__doc__)
        return

    opts = parse_args(raw_args)

    # ── 登录模式 ────────────────────────────────────────────────────────────────
    if opts["login"]:
        NotebookLMBrowser().do_login()
        return

    # ── 正常运行 ────────────────────────────────────────────────────────────────
    topic = opts["topic"]
    collector = Collector()

    # 没有手动指定主题时，自动从第一个 URL 的页面标题提取
    if not topic:
        if opts["urls"]:
            log.info("[Pipeline] 未指定主题，自动从 URL 提取标题...")
            topic = collector.extract_title(opts["urls"][0])
        else:
            log.error("请提供研究主题或至少一个 URL")
            return

    if not check_auth():
        return

    print(f"\n{'='*60}")
    print(f"🔬 研究主题  : {topic}")
    print(f"📦 产物类型  : {opts['deliverable']}")
    print(f"🌐 URL 数量  : {len(opts['urls'])}")
    print(f"📁 本地文件夹: {opts['local_folder'] or '无'}")
    print(f"{'='*60}\n")

    # ── Module A：采集 ──────────────────────────────────────────────────────────
    raw_content = ""
    try:
        if opts["local_folder"]:
            raw_content = collector.read_local_folder(opts["local_folder"])
        elif opts["urls"]:
            raw_content = collector.fetch_urls(opts["urls"])
        else:
            log.warning("未提供 URL 或本地文件夹，将以研究主题直接驱动分析")
            raw_content = f"研究主题：{topic}\n\n请对此主题进行全面深度分析。"
    except Exception as e:
        log.error(f"[Pipeline] 采集阶段失败: {e}")
        return

    # ── Module B：NotebookLM 分析 ───────────────────────────────────────────────
    nlm = NotebookLMBrowser()
    analysis_result = ""
    try:
        analysis_result = nlm.create_and_analyze(
            title=f"{topic}_研究库",
            content=raw_content,
            deliverable=opts["deliverable"],
            source_url=opts["urls"][0] if opts["urls"] else "",
        )
        log.info(f"[Pipeline] ✅ NotebookLM 分析完成，结果长度: {len(analysis_result)} 字符")
    except Exception as e:
        log.error(f"[Pipeline] ❌ NotebookLM 分析失败: {e}")
        analysis_result = (
            f"[自动分析未能完成]\n\n"
            f"错误信息: {e}\n\n"
            f"原始采集内容预览（前 2000 字）:\n\n{raw_content[:2000]}"
        )

    # ── Module C：写入 Obsidian ─────────────────────────────────────────────────
    writer = ObsidianWriter()
    try:
        output_path = writer.write(
            topic=topic,
            content=analysis_result,
            tags=["研究报告", "自动生成", topic[:20]],
            source_urls=opts["urls"],
        )
        print(f"\n{'='*60}")
        print(f"✅ 全流程完成！")
        print(f"📄 输出文件: {output_path}")
        print(f"💡 在 Obsidian 中按 Ctrl+R 刷新，或重启 Obsidian 即可看到新文件")
        print(f"🐛 Debug 截图路径: {DEBUG_DIR}")
        print(f"{'='*60}\n")
    except Exception as e:
        log.error(f"[Pipeline] ❌ 写入 Obsidian 失败: {e}")


if __name__ == "__main__":
    main()
