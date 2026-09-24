# 第三方技能来源与许可（skills/ 目录）

本目录下部分技能来自第三方开源项目。按各自许可（均为 **MIT**）在此保留版权声明与许可全文。

---

## 1. ui-ux-pro-max 系列（7 个技能）

| 项 | 内容 |
|---|---|
| 上游项目 | nextlevelbuilder/ui-ux-pro-max-skill |
| 许可 | MIT，Copyright (c) 2024 Next Level Builder |
| 引入版本 | v2.13.0（skill.json），上游提交 `e4f4547` @ 2026-08-26 |
| 本仓库内的技能目录 | `banner-design/`、`brand/`、`design/`、`design-system/`、`slides/`、`ui-styling/`、`ui-ux-pro-max/` |
| 引入方式 | **原样引入**。含 `ui-styling/canvas-fonts/` 下的字体文件（该技能的画布渲染会去读这个目录，故不可删）。仅清除了上游带进来的测试残留 `scripts/.coverage` |
| 本地更新源 | `skills/ui-ux-pro-max-skill/`（上游完整克隆，**663 个文件已随本仓库一并入库**）。为让文件本身能提交进去，克隆内嵌的 `.git` 已移到 `local/vendor/ui-ux-pro-max-skill.git`（`local/` 整体 git 忽略） |
| 更新流程 | `local/脚本/tools/sync-ui-ux-skills.ps1`（拉上游 → 重新覆盖本目录） |

---

## 2. 由 agency-agents 改编的专家技能

| 项 | 内容 |
|---|---|
| 上游项目 | msitarzewski/agency-agents |
| 许可 | MIT，Copyright (c) 2025 AgentLand Contributors |
| 引入版本 | 上游提交 `053ddbb` @ 2026-09-21 |
| 本仓库内的技能目录 | `gis-3d-scene/`、`web-gis/`、`gis-qa/`、`rag-pipeline/`、`data-viz/`、`db-optimizer/`、`prompt-engineer/` |
| 引入方式 | **改编**（不是原样引入）：从上游对应角色文件提炼可执行规则与红线，重写为中文，去掉人格化装饰（color/emoji/vibe），并结合本项目的实际模块与红线做本地化 |
| 上游完整角色库 | 299 个角色，本次只取与本项目相关的 7 个；需要再取时从上游重新克隆 |

---

## 许可全文

### MIT License — nextlevelbuilder/ui-ux-pro-max-skill

```
MIT License

Copyright (c) 2024 Next Level Builder

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### MIT License — msitarzewski/agency-agents

```
MIT License

Copyright (c) 2025 AgentLand Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
