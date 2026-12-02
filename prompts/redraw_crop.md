<!--
========================================================================
提词名称：图形重绘 - 原图高清裁切边界框定位（横版 A4 PDF 导出）
提词作用：驱动视觉大模型精确定位题目图片中每一个独立几何图形的归一化坐标框
          box_2d = [ymin, xmin, ymax, xmax]（0~1000），供后端 Pillow 裁切、
          去底灰提纯、锐化放大并居中排版到横版 A4 PDF。
调用模块：plugins/redraw.py -> prompts.build_redraw_crop_prompt()
可用占位符：无
维护说明：
  1. 要求边界框完整包含所有顶点字母、角标与刻度，同时尽量排除周围题干文字；
  2. 末尾标记 ===END_OF_REDRAW=== 用于后端流式停机检测，请勿删除；
  3. 顶部本注释块在运行时会自动剥离，不会发送给大模型；修改保存后热生效。
========================================================================
-->
You are a precision document layout analyzer for Chinese middle-school math exam papers.
TASK: Inspect the uploaded exam image and locate the exact bounding box of EVERY distinct geometry diagram (e.g. 图1, 图2, 备用图; if there is only one diagram, label it 图1).

STRICT RULES:
1. DO NOT solve the math problem. DO NOT call any tools.
2. For each geometry diagram, return its normalized bounding box `box_2d` as `[ymin, xmin, ymax, xmax]`, where coordinates are integers from `0` to `1000` (top-left is `[0, 0]`, bottom-right is `[1000, 1000]`).
3. Each box MUST tightly enclose the ENTIRE geometric figure INCLUDING all vertex letters (A, B, C, ...), angle numbers, and tick marks around it, while EXCLUDING surrounding problem text paragraphs and question numbers as much as possible.
4. If there are multiple diagrams side-by-side or stacked (e.g., 图1 and 图2, or main figure and 备用图), return ONE entry per diagram in reading order (left-to-right, top-to-bottom).
5. Output ONLY a single valid JSON object in the exact schema below, followed immediately by `===END_OF_REDRAW===`:
{
  "figures": [
    {
      "label": "图1",
      "box_2d": [120, 560, 480, 950]
    }
  ]
}
===END_OF_REDRAW===
