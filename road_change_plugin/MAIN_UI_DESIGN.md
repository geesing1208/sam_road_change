# 主界面设计与验收记录

2026-11-04。范围仅为 PySide6 / Qt Widgets 主页面；未打包、发布或推送。

## 设计规范

- 主页面作用域：`roadChangeHome`。保留原有其他页面样式，新增选择器仅作用于主页面后代。
- 浅色背景 `#f5f6f8`，卡片白色，正文 `#202124`，辅助文字 `#626975`，边框 `#e3e6eb`，主操作蓝色 `#0067c0`。宿主深色调色板使用对应深色配色。
- 文字继承宿主字体：正文至少 9 pt；应用标题正文 +5 pt，卡片标题 +1 pt，指标值 +7 pt，指标说明正文 -1 pt。无全局字体、调色板或 stylesheet 修改。
- 卡片间距 12、页面内边距 14、卡片圆角 10、按钮圆角 6，均为逻辑像素，由 Qt 随 DPI 缩放。
- 主操作为蓝色实心，次操作为白底边框，低频高级设置为轻量文字按钮；保留键盘焦点边框。未引入 QFluentWidgets 等依赖。
- `InfoCard`、`StatusPill`、`ProjectMetaRow` 为主页面可复用组件。卡片内容按自然高度排列，不为填满窗口拉伸。
- 项目名称、数据状态、区域和期次数及配置/切换操作集中展示；窄窗自动换行。
- 三个步骤沿用现有证据与事件确定状态；序号与颜色辅助辨认，文字保留已完成、等待、运行、失败等含义。
- 五项指标按宽度及字体采用 5/3/2 列，极窄且字体较大时退为 1 列。零值正常显示；缺失显示未评价；不可读或无效指标显示异常，不推断精度优劣。
- 日志计数与展开入口固定在底部。运行进度、错误反馈及开始/取消操作保持固定可见，业务内容可纵向滚动。
- 保留 `hostStyled=True` 的宿主接管开关。监听宿主调色板变化及重新挂接；不修改宿主、兄弟控件或 QApplication 的样式。

## 修改边界

新增 `plugin/ui/home_design.py`；调整 `plugin/widget.py`、`plugin/ui/task_overview.py`、`plugin/ui/result_summary.py`。
新增 `tests/test_main_design.py`；`test_workbench.py` 仅更新窄窗指标列数断言。
未改变 Controller/Runner、Plugin API、六个 Signals、result_type、算法、数据模型及输出格式。现有用户算法与报告修改保留。

## 验证

- `test_main_design.py`：6/6，包括中文字体下默认窗口完整展示、窄窗主操作可见、指标缺失/零值/异常、配置页前后像素一致、嵌入宿主样式隔离和动态调色板切换、运行失败反馈。
- `test_workbench.py`：18/18。
- `test_plugin.py`：16/16。
- `test_change_review_ui.py`：26/26。
- `test_ui_processing.py`：38/39；唯一失败是数据配置页在 300 像素宽时有 2 像素横向溢出。使用 Git HEAD 的原始 UI 副本执行同一测试，复现完全相同的失败，属于改造前已有问题。本次未扩大范围改配置页。
- 总计 105 项，104 项通过，1 项确认属于已有失败。`standalone.py --check` 与 `git diff --check` 通过。
- 实际使用 Windows Qt 平台启动合成数据界面，截图覆盖完成、未评价、运行、失败、日志、欢迎页及 300/360/820/1280 宽度。默认完成页无需滚动；窄窗无横向滚动，运行状态的取消操作可见。
- 设备比例检查：实际 DPR 1.5、2、3、4。桌面原生 DPR 为 2；QT_SCALE_FACTOR=1.5/2 分别得到实际 3/4，另用 0.75 得到实际 1.5。每个目录的 checks.json 记录真实尺寸和 DPR；极高比例下 Windows 会将部分窗口限制到可用屏幕范围。
- 截图使用合成临时项目，不代表真实道路数据精度。没有运行真实模型或完整遥感流水线；宿主验证使用合成 QWidget 容器，未接入实际 GIS 宿主，也未测试跨不同 DPI 的实体显示器拖动。

## 截图与复现

本机交付目录：`C:/Users/zhoum/Documents/Codex/2026-11-04/task/ui-redesign/`。
`before/` 和 `after/` 是相同离屏渲染环境的前后对比；`after-native/` 是实际 Windows 平台、DPR 2 截图；`native-150-percent/` 为实际 DPR 1.5。`after-dpi150/`、`after-dpi200/` 实际 DPR 分别为 3、4，以各自 checks.json 为准。
`capture_ui.py` 是本次截图工具；使用临时合成数据，不运行模型。

在插件目录用 `gui_env/python.exe -B -m unittest discover -s tests -p test_main_design.py` 可复验新增测试。日常启动继续使用 `start_plugin.bat`。

下一阶段建议：用户确认主页面后，再将这些规范用于数据配置和复核页面，并同时修复已记录的配置页极窄窗口溢出。本阶段没有提前修改这些页面。


---
以下为 2026-11-05 最终设计实装记录，优先于上方旧版记录。

# 最终设计实装与验证（2026-11-05）

范围：实际 PySide6 主界面、独立窗口标题栏、数据配置、局部重跑、折叠入口和运行日志。未打包、提交或推送。

## 已实现

- 主界面保留单个连续三阶段流程；人工复核、成果目录常显；精度评价默认折叠。正常状态中多余说明移至工具提示，失败、运行、草稿变更等必要反馈保留。
- 首页画布上限为 892×609 逻辑像素，宽窗口不再拉伸阶段起点与生产按钮；较小窗口换行和滚动。
- 独立模式使用一层 40 像素外层标题栏，logo 和名称只出现一次；最小化、最大化/还原、关闭按钮贴顶。标题可拖动和双击最大化。首页、配置页、重跑页共用窗口控制。嵌入模式不安装独立窗口标志或窗口按钮。
- 按后续反馈缩小字体，改为单一浅色表面，去掉圆角框套矩形框。
- 数据配置按本机设计图组织区域、范围、期次表、导入操作、可折叠参考影像和真值、草稿说明、放弃修改和保存检查。现有数据草稿、导入、保存、取消行为保持。
- 局部重跑使用两组可滚动勾选列表、全选/清空和仅重建长时序入口。单区域不显示多区域选择；多区域仍保留选择与跨区域全选。选中后展示既有影响范围与复核保护提示；重跑说明可展开，配置变化时自动展开。
- 折叠按钮、日志筛选、复制、目录和日志内容区使用一致的字体、边界和圆角。

## 验证

- 六组 unittest 合计 **120/120 通过**：test_main_design、test_workbench、test_ui_processing、test_configuration_drafts、test_image_import、test_project_state。
- 原生 Windows Qt 实际启动并点击验证：最大化、还原、最小化、关闭；关闭按钮顶部 y=0。
- 实际交互验证：配置期次编辑后取消不改变输入、参考与真值展开/收起、重跑勾选/取消与范围联动、精度评价折叠、日志警告计数。
- 300 像素窄窗无横向溢出；全套相关测试覆盖保存、丢弃、重跑多区域选择、人工复核保护和输出入口。
- 原生截图在 DPR 2.0 与 1.5 下通过相同交互检查。主界面 892×609，数据配置 966×653，局部重跑 836×571，均为逻辑像素。
- standalone.py --check 与 git diff --check 通过。

## 本地证据

- `exact-home-preview/collapsed.png`：当前主界面，1784×1218 实际像素。
- `exact-home-preview/configuration.png`：数据配置。
- `exact-home-preview/rerun.png`：局部重跑。
- `exact-home-preview/rerun-selected.png`：选择后的影响范围。
- `exact-home-preview/expanded.png`：精度评价展开。
- `exact-home-preview/logs.png`：运行日志与警告计数。
- `exact-home-preview/configuration-narrow.png`：配置窄窗。
- `exact-home-preview/checks.json` 与 `exact-home-dpi150/checks.json`：DPR 与交互结果。
- `inspect_reference_pages.py`：可复现的原生 Qt 截图和交互检查脚本。

## 限制

截图使用临时合成项目，日期和结果数量与用户真实项目可能不同。没有运行真实影像推理或真实 GIS 宿主；宿主隔离通过合成 QWidget 测试。没有验证跨实体显示器拖动。在线反馈附件未能下载；已实际查看三张本地最终设计图。主图原文件为 1785×1218，Qt 在 DPR 2 下采用 1784×1218（892×609 逻辑像素）；后续用户要求的紧凑外层标题栏、缩小字体与单层边界优先于原图装饰。



---
# 最新主界面比例与遗漏样式验证

2026-11-05。本记录覆盖此前固定画布高度、40 像素标题栏的旧方案。

三处遗漏样式已处理：项目菜单使用局部紧凑样式；高级设置为 640 像素以内的内容区，数值输入宽 106，宽窗双列、窄窗单列；日志筛选限宽 210，复制/目录入口保留，文本及底栏统一。完整保留五个菜单操作、参数更新与检查连接、日志分类、警告及错误反馈。

原生 Qt 实测（逻辑像素）：

| 项目 | 实测 |
| --- | --- |
| 默认启动尺寸（可调整） | 1000×640 |
| 标题栏 | 52 高，标题 18 px |
| 项目区 | 76 高 |
| 任务区 | 188 高，区域标题 16 px |
| 连续流程区域 | 928 宽；节点 30×30，连接线各 100 |
| 成果操作区 | 70 高 |
| 人工复核 / 成果目录按钮 | 160×38 / 164×38，间距 12 |
| 步骤和按钮文字 | 14 px |
| 精度评价折叠行 | 55 高 |
| 日志底栏 | 48 高 |
| 左右内容边距 | 36 |

没有固定窗口大小或内容高度。内容宽度上限 1100，流程宽度上限 950；窄窗换行与滚动访问。长项目名按可用宽度省略显示，完整名称和路径仍在工具提示中。

验证：

- 六组回归测试 120/120 通过：主界面、工作台、处理 UI、配置草稿、影像导入、项目状态。
- 原生 Windows Qt 在 DPR 2.0 与 1.5 下得到相同逻辑像素测量。
- 实际展开菜单、高级设置和日志，检查五个菜单项、参数滚动访问、日志筛选/复制、警告保留、300/360 像素窄窗按钮可访问。
- 主界面验证了 300×550、1000×640、1280×800 及最大化/还原，未出现横向溢出。
- standalone.py --check、git diff --check 通过。
- 最后一项首次布局测试增加了 20 ms 的事件队列等待，与原生 Qt 延迟响应式布局保持一致；未取消任何功能或溢出断言。

截图：本目录 `main.png`；同级 `../remaining-styles-preview/` 中的 `project-menu.png`、`advanced.png`、`logs.png`。DPR 1.5 证据在 `../proportion-preview-dpi150/`。

未打包、提交或推送。未运行真实影像推理或真实 GIS 宿主；截图采用临时合成项目。



## 2026-11-05 · Remaining dialogs and manual review

- New Project uses the same local reference-page style; project name and location remain editable, with back/cancel behavior unchanged.
- Project Location is now a read-only styled dialog. Full paths remain selectable; the existing menu action opens current model/output values.
- Removed the document icon from the top bar. The bottom log accordion remains available.
- Manual review and its summary share local blue/pale surfaces, 14px controls, 16px heading, 34px ordinary buttons and 38px judgement buttons. Summary rows are 38px with aligned counts and unchanged result states.
- Permanent image navigation instructions moved into image tooltips. Loading, missing-image and partial-data warnings remain visible. Autosave status and the distinction between recorded decisions and applied official outputs remain explicit.
- No review service, persistence, source geometry or publishing behavior changed. Verification uses synthetic replies and temporary projects only.

## 2026-11-05 · Review density and window controls

The latest refinement prioritizes the user's clarification about excessive text and window controls. Review and summary now have one 52px outer title bar; review exposes minimize/maximize/restore/close and summary maximize/restore/close. Candidate rows are single-line 38px rows, explicit selected status appears once, and routine footer prose is removed. Apply is next to save state; actionable messages remain conditional. Compact judgement/navigation controls wrap at narrow widths. Summary initial height follows row count. Persistence and publication guards remain unchanged. See the task workspace review-layout-final/validation.md and its native Qt checks for evidence.
