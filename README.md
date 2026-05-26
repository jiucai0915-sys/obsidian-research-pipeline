# obsidian-research-pipeline

Paste a URL to Claude Code, get a structured AI research report in your Obsidian vault. Fully automated.

## What it does

1. Paste any URL to Claude Code
2. Pipeline scrapes the page content
3. Submits to NotebookLM for deep AI analysis
4. Saves report as `.md` in your Obsidian vault with YAML frontmatter and `[[wikilinks]]`

Supports: websites, Wikipedia, YouTube, WeChat articles, Zhihu, 36kr, and more.

---

## Quick Start

### 1. Install dependencies

```bash
pip install playwright requests beautifulsoup4
playwright install chromium
```

If you use a proxy:
```bash
set HTTPS_PROXY=http://127.0.0.1:7890
playwright install chromium
```

### 2. Configure paths in pipeline.py

```python
VAULT_PATH   = Path(r"C:\your\obsidian\vault")
PROXY_SERVER = "http://127.0.0.1:7890"   # or "" to disable
```

### 3. First-time Google login

```bash
python pipeline.py --login
```

A browser opens. Log in to Google, confirm you see NotebookLM, press Enter. Session saved automatically.

### 4. Use it

Paste a URL to Claude Code — pipeline runs automatically.

Or run directly:
```bash
python pipeline.py https://example.com/article
python pipeline.py "My Topic" https://example.com/article
python pipeline.py https://url1.com https://url2.com
```

---

## Feishu Document Import

```bash
python feishu_sync.py --login        # first time only
python feishu_sync.py https://your-feishu-link
```

---

## Claude Code Skill

Install `obsidian-research-pipeline.skill` in Claude Code to enable auto-trigger when you paste a URL.

---

## Output Format

```
YYYYMMDD_[topic]_research_report.md
```

Includes YAML frontmatter, source URLs, full AI analysis, and `[[wikilinks]]` for Obsidian graph view.

---

## Troubleshooting

| Error | Fix |
|---|---|
| Google login expired | Run `python pipeline.py --login` |
| Executable doesn't exist | Run `playwright install chromium` |
| Vault path not found | Check VAULT_PATH in pipeline.py |
| Report too short | Check pipeline_debug/ screenshots |

---

## Requirements

- Python 3.9+
- Google account (for NotebookLM)
- Obsidian (local vault)
- Claude Code CLI
