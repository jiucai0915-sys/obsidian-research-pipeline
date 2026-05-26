# obsidian-research-pipeline

> 粘贴一个链接，自动完成研究、分析、存档。

把任意网页链接发给 Claude Code，系统自动抓取内容、通过 NotebookLM 进行 AI 深度分析，最终将结构化研究报告保存到你的 Obsidian 知识库。全程无需人工干预。

---

## 效果示例

输入一个链接：
```
https://mp.weixin.qq.com/s/xxxxxx
```

几分钟后，Obsidian 里自动出现：
```
20260524_文章标题_研究报告.md
```

报告包含：
- YAML 属性（标题、日期、来源链接、标签）
- 数据来源
- NotebookLM 生成的深度分析（核心主题、主要观点、重要数据、结论）
- 自动注入的 `[[双向链接]]`，与其他笔记形成知识图谱

---

## 工作原理

```
用户输入 URL
     │
     ▼
┌─────────────────────────────┐
│  Module A：内容采集器        │
│                             │
│  普通网页 → requests 直接抓 │
│  微信公众号 → Playwright    │
│            模拟真实浏览器    │
│  Wikipedia → 专用解析器     │
│            过滤侧边栏/分类   │
└──────────────┬──────────────┘
               │ 文章正文文本
               ▼
┌─────────────────────────────┐
│  Module B：NotebookLM 分析  │
│                             │
│  1. Playwright 打开浏览器   │
│  2. 新建笔记本              │
│  3. 添加来源                │
│     - 公开网页 → URL 来源   │
│     - 微信等 → 上传文件     │
│  4. 等待 AI 索引完成        │
│  5. 发送分析提问            │
│  6. 等待回复生成            │
│  7. 提取分析文本            │
└──────────────┬──────────────┘
               │ AI 分析结果
               ▼
┌─────────────────────────────┐
│  Module C：Obsidian 写入器  │
│                             │
│  生成 YAML frontmatter      │
│  注入 [[wikilinks]]         │
│  写入 .md 文件到 Vault      │
└─────────────────────────────┘
               │
               ▼
   Obsidian 知识库中的研究报告
```

### 各类链接的处理策略

| 链接类型 | 采集方式 | NotebookLM 来源方式 |
|---|---|---|
| 微信公众号 | Playwright 浏览器抓取 | 文件上传 |
| Wikipedia | requests + 专用解析 | URL 直接提交 |
| YouTube | requests（抓描述） | URL 直接提交 |
| 36kr / 知乎 / 新闻 | requests | URL 直接提交 |
| 飞书文档 | feishu_sync.py 独立处理 | — |

### 为什么用 NotebookLM 而不是直接用 Claude 分析？

NotebookLM 是 Google 专为"基于文献的深度研究"设计的 AI 工具：
- 能完整索引整篇文章，不受上下文窗口限制
- 生成的分析严格基于来源内容，不会"幻觉"
- 支持多来源交叉分析

---

## 安装

### 1. 克隆仓库

```bash
git clone https://github.com/jiucai0915-sys/obsidian-research-pipeline.git
cd obsidian-research-pipeline
```

### 2. 安装 Python 依赖

```bash
pip install playwright requests beautifulsoup4
playwright install chromium
```

使用代理时：
```bash
set HTTPS_PROXY=http://127.0.0.1:7890   # Windows
playwright install chromium
```

### 3. 修改配置

打开 `pipeline.py`，修改以下两处：

```python
# 你的 Obsidian vault 文件夹路径
VAULT_PATH = Path(r"C:\Users\你的名字\obsidian\vault")

# 代理地址，不用代理就改成 ""
PROXY_SERVER = "http://127.0.0.1:7890"
```

同时修改文件顶部的环境变量：
```python
os.environ["HTTP_PROXY"]  = "http://127.0.0.1:7890"
os.environ["HTTPS_PROXY"] = "http://127.0.0.1:7890"
```

### 4. 首次 Google 登录（只需一次）

在自己的终端里运行（不能通过 Claude 的 bash 工具运行，因为需要手动操作浏览器）：

```bash
python pipeline.py --login
```

浏览器会打开 NotebookLM，完成 Google 账号登录后，回到终端按 Enter。登录状态保存在 `google_auth_state.json`，后续自动复用，无需重复登录。

---

## 使用方法

### 方式一：Claude Code 自动触发（推荐）

安装 `.skill` 文件后，直接在 Claude Code 对话框粘贴链接即可，无需任何命令：

```
https://mp.weixin.qq.com/s/xxxxxx
```

多个链接合并为一篇报告：
```
https://url1.com
https://url2.com
```

### 方式二：命令行直接运行

```bash
# 单个链接，自动提取标题作为主题
python pipeline.py https://example.com/article

# 指定主题名称
python pipeline.py "AI Agent 趋势" https://example.com/article

# 多个链接合并分析
python pipeline.py https://url1.com https://url2.com
```

### 飞书文档导入

```bash
# 首次登录（只需一次）
python feishu_sync.py --login

# 导入文档
python feishu_sync.py https://your-company.feishu.cn/docx/xxxxxx
```

---

## 输出格式

文件名：`YYYYMMDD_主题名称_研究报告.md`

```markdown
---
title: "主题名称 研究报告"
date: 2024-01-01
time: "14:30"
tags: ["研究报告", "自动生成", "主题名称"]
sources: ["https://..."]
generated_by: NotebookLM + pipeline.py
topic: "主题名称"
---

# 主题名称 深度研究报告

> 由 pipeline.py 自动生成 · 2024-01-01 14:30

## 数据来源
- https://...

## NotebookLM 分析结果

（AI 生成的完整分析内容）

---
*关联节点：[[研究索引]] · [[主题名称]] · [[自动化工作流]]*
```

---

## 故障排查

| 错误信息 | 解决方法 |
|---|---|
| `Google 登录已失效` | 重新运行 `python pipeline.py --login` |
| `Executable doesn't exist` | 重新运行 `playwright install chromium` |
| `Obsidian Vault 路径不存在` | 检查 pipeline.py 中的 `VAULT_PATH` |
| 报告内容过短（< 300 字） | 查看 `pipeline_debug/` 文件夹中的截图排查 |
| 微信文章内容为空 | 微信可能触发了安全验证，稍后重试 |

---

## 依赖环境

- Python 3.9+
- Google 账号（用于 NotebookLM）
- Obsidian（本地 vault）
- Claude Code CLI（用于自动触发 .skill 功能）

---

## 文件说明

| 文件 | 说明 |
|---|---|
| `pipeline.py` | 主流水线：采集 → NotebookLM → Obsidian |
| `feishu_sync.py` | 飞书文档专用导入工具 |
| `obsidian-research-pipeline.skill` | Claude Code 技能包，实现自动触发 |
| `google_auth_state.json` | Google 登录状态（自动生成，勿提交到 git） |
| `feishu_browser_state.json` | 飞书登录状态（自动生成，勿提交到 git） |

