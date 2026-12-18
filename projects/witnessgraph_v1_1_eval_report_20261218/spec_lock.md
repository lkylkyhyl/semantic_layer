<!-- ppt-master-schema: spec-lock/v1 -->
# Execution Lock

## canvas
- format: PPT 16:9
- viewBox: 0 0 1280 720

## communication
- primary_language: zh-CN
- audience: 导师及数据库/语义层研究课题组成员，熟悉本体构建、数据湖与大模型评测，关注实验公平性与方法真实优势边界
- objective: 按三基准各一页、三基线一页、基线实测（C工程修复版）与 v1.1 质量/速度/成本的顺序汇报全量公平配对实验结果，支撑课题组客观评估 v1.1 核心优势边界并明确 v1.2 攻关方向
- core_message: 在统一 Qwen3.8-27B 与工程修复强基线的公平配对评测下，WitnessGraph v1.1 实现 357/357（100%）零失败交付与数量级速度/成本优势并在三基准均居第一，同时精准暴露出 OB 属性语义/层次与 Burr 真实大库的明确升级靶点
- consumption_mode: balanced

## mode
- mode: custom
- mode_references: briefing, pyramid
- mode_behavior: 严格遵循用户指定的顺序结构（三基准各一页→三基线方法一页→基线实测结果→v1.1 质量/速度/成本）：基准与方法介绍页采用 briefing 的平行等权结构便于扫读对照，实测数据与总结页结合 pyramid 的判断句标题与结论前置，每页配有明确数据口径与溯源注脚。

## visual_style
- visual_style: custom
- visual_style_references: data-journalism, swiss-minimal
- visual_style_behavior: 以 data-journalism 主导多栏数据表、微图表、统计指标条与底栏出处线，以 swiss-minimal 约束严格栅格对齐、直角/极微圆角平面与零装饰留白；色块仅按语义编码（基线冷灰蓝、WitnessGraph 主深蓝/重点琥珀标出差距与加速倍数），无重阴影与花哨渐变。

## colors
- background: #F8FAFC
- secondary_bg: #FFFFFF
- primary: #0F294A
- accent: #D97706
- secondary_accent: #2563EB
- body_text: #1E293B
- secondary_text: #64748B
- divider: #CBD5E1
- grid: #E2E8F0
- positive: #059669
- negative: #DC2626

## typography
- font_family: Microsoft YaHei, Arial, sans-serif
- title_family: SimSun, Cambria, serif
- body_family: Microsoft YaHei, Arial, sans-serif
- display_family: Arial, Microsoft YaHei, sans-serif
- cover_title: 54
- kpi_hero: 42
- title: 38
- subtitle: 30
- lead: 24
- body: 22
- annotation: 18
- kicker: 16
- footnote: 14

## icons
- library: tabler-outline
- stroke_width: 2
- inventory: tabler-outline/database, tabler-outline/table, tabler-outline/chart-bar, tabler-outline/clock, tabler-outline/coins, tabler-outline/cpu, tabler-outline/shield-check, tabler-outline/target, tabler-outline/stack-2, tabler-outline/code, tabler-outline/bolt, tabler-outline/alert-triangle, tabler-outline/checklist, tabler-outline/arrows-join-2, tabler-outline/file-analytics

## page_rhythm
- P01: anchor
- P02: dense
- P03: dense
- P04: dense
- P05: breathing
- P06: dense
- P07: dense
- P08: dense
- P09: anchor

## page_visualizations
- P06: chart/grouped_bar_chart
- P07: table/comparison_matrix
- P08: chart/horizontal_bar_chart

## pptx_structure
- mode: flat

## forbidden
- `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>`, `<set>`, `<script>` / event attributes, `<iframe>`
- HTML named entities in text; write typography as raw Unicode and escape XML reserved characters
