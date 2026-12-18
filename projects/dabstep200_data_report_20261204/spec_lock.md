<!-- ppt-master-schema: spec-lock/v1 -->
# Execution Lock

## canvas
- format: PPT 16:9
- viewBox: 0 0 1280 720

## communication
- primary_language: zh-CN
- audience: 课题组导师、师兄及研究团队成员，熟悉语义层与 DABstep/KramaBench 基准背景，需要对齐一手实验数据、差距拆解、跨库泛化瓶颈与下一步建层方向
- objective: 完整呈现 DABstep 200 题与 KramaBench 10 题参考一手数据，进一步拆解自动语义层与人工标准语义层的量化差距、定位四阶段跨数据集泛化瓶颈，并明确离线反证建层主线（兼述 Codex 语义合成验真备选思路）
- core_message: 现有自动语义层（25.5%–33.0%）距标准语义层（51.0%–54.0%，并集 69.5%）落差显著；问题主战场在离线数据反证、双轴不确定性标定与跨源规则发现，下一步主攻离线自动建层算法并辅以三步先导量差验证
- consumption_mode: balanced

## mode
- mode: custom
- mode_references: briefing
- mode_behavior: 以 briefing 为唯一目录基底：保持客观严谨、以数据说话的科研汇报口径，按「封面与口径→DABstep 200题一手实测三页→KramaBench 10题参考→自动层与标准层差距拆解→四阶段跨库泛化瓶颈诊断→离线建层主线与语义合成验真备选」递进展开。

## visual_style
- visual_style: swiss-minimal

## colors
- background: #FAFAFA
- secondary_bg: #F1F3F6
- primary: #1B365D
- accent: #C84B31
- secondary_accent: #2E6F7E
- body_text: #1F2937
- secondary_text: #5B6472
- divider: #D6DBE2
- grid: #E5E8EE

## typography
- font_family: Microsoft YaHei, Arial, sans-serif
- title_family: SimSun, Cambria, serif
- body_family: Microsoft YaHei, Arial, sans-serif
- cover_title: 54
- hero_number: 44
- title: 42
- subtitle: 32
- lead: 26
- body: 24
- annotation: 18
- footnote: 14

## icons
- library: tabler-outline
- stroke_width: 2
- inventory: tabler-outline/database, tabler-outline/chart-bar, tabler-outline/table, tabler-outline/shield-check, tabler-outline/clock, tabler-outline/cpu, tabler-outline/file-analytics, tabler-outline/layers-subtract

## page_rhythm
- P01: anchor
- P02: dense
- P03: dense
- P04: dense
- P05: breathing
- P06: dense
- P07: dense
- P08: breathing

## page_visualizations
- P02: chart/grouped_bar_chart
- P03: table/metric_table
- P04: table/comparison_matrix
- P05: table/record_table
- P06: chart/stacked_bar_chart

## pptx_structure
- mode: flat

## forbidden
- `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>`, `<set>`, `<script>` / event attributes, `<iframe>`
- HTML named entities in text; write typography as raw Unicode and escape XML reserved characters
- 不要出现一些莫名其妙的英文 (user)
