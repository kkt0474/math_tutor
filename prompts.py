#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
初中几何交互微课 - 中心化提词模板加载引擎 (prompts.py)
=======================================================
功能说明：
1. 统一从工作区 `prompts/*.md` 目录按需热读取所有 AI 提词模板（修改保存即生效，无需重启服务）；
2. 加载时自动剥离每个 `.md` 模板顶部的 `<!-- ... -->` 说明注释块，既方便人工维护又零 Token 浪费；
3. 采用安全的 `{{PLACEHOLDER}}` 双大括号替换机制，彻底规避提词中 JSON 花括号与 LaTeX 公式冲突；
4. 继续以 `.antigravity/AGENTS.md` 作为中考教学与 GeoGebra 绘图铁律的单一信任源；
5. 统一对外提供 6 大场景提词构造函数：
   - build_transcription_prompt()   -> prompts/transcription.md
   - build_reasoner_prompt()        -> prompts/reasoner.md
   - build_strict_json_prompt()     -> prompts/direct_solve.md
   - build_redraw_vector_prompt()   -> prompts/redraw_vector.md
   - build_redraw_crop_prompt()     -> prompts/redraw_crop.md
   - get_followup_export_template() -> prompts/followup_export.md
"""

import re
from pathlib import Path
from typing import Dict, Optional

from config import AGENTS_MD_PATH, WORKSPACE_DIR, get_logger

logger = get_logger()

# 中心化提词模板目录（注意：该目录刻意不放 __init__.py，确保 import prompts 始终指向本模块）
PROMPTS_DIR: Path = WORKSPACE_DIR / "prompts"

# 匹配文件开头的 HTML 说明注释块（<!-- ... -->）
_LEADING_COMMENT_RE = re.compile(r"^\s*<!--[\s\S]*?-->\s*", re.MULTILINE)

# ==========================================
# 1. 强制 JSON 输出结构契约模板
# ==========================================
JSON_SCHEMA_TEMPLATE: str = """{
  "viewConfig": {
    "hasAxes": true,
    "bounds": { "xmin": -8.5, "xmax": 9.5, "ymin": -7.5, "ymax": 4.5 }
  },
  "encouragement": "结合本题核心几何模型与解题心得的一句精炼、温暖或幽默的数学双关鼓励寄语（25字以内，如：心态转个弯，就像补齐了一线三垂直，难题豁然开朗）",
  "questions": [
    {
      "title": "第(1)问：...",
      "thoughtAnalysis": "* **【💡 题眼信号识别（破题开关）】**：明确指出题干哪句原话是关键开关，看到该条件第一反应联想到什么几何定理/模型；\\n* **【🧭 人类解题思维路线】**：按照人类探索思维（要求什么 -> 缺什么 -> 由题眼搭桥连通已知 -> 逻辑闭环）引导用户一步步破局，转化为人类可复用的思维方式，不罗列机械算数细节。",
      "steps": [
        {
          "name": "步骤短标题（如：构造一线三垂直全等 △BCD ≌ △EMB）",
          "modelName": "本步核心模型或思路（如确实用到一线三垂直/8字全等/倍长中线/截长补短/手拉手等经典模型必须明确写出模型名；若无辅助线常规推导则写方法概述）",
          "explanation": "【💡 辅助线是怎么想到的？】观察图形发现 [现有几何特征/残缺信号，如已有两个直角在一线上形成一线两垂直]，为了 [连接什么已知条件与目标]，因此想到过点 X 作 YY（补全第三个垂直）。\\n因为 [条件1]，所以 [结论1]。\\n因为 [条件2]，所以 [结论2]。\\n结合以上推导，==所以 [本步最终证明或达成的核心结论]==",
          "ggbCommands": [
            "O = (0, 0)",
            "A = (0, 3)",
            "segOA = Segment(O, A)",
            "SetColor(segOA, \\"#38BDF8\\")"
          ]
        }
      ],
      "solutionMarkdown": "#### 【中考规范书写过程】\\n解：\\n1. ...（纯粹的中考规范书写步骤，支持标准 LaTeX 公式如 $\\\\triangle AOB \\\\cong \\\\triangle CFA$）"
    }
  ]
}"""

# 兜底规范（当 .antigravity/AGENTS.md 不存在时作为后备单一信任源）
DEFAULT_TEACHING_RULES: str = """【GeoGebra 指令与讲题引导核心铁律】：
1. 视觉方位 1:1 对齐原图（严禁旋转或扭曲原图形状）。
2. 第 1 步（steps[0]）必须是纯粹的原题图，严禁画出任何辅助线或辅助点。
3. 凡作辅助线必须以“【💡 辅助线是怎么想到的？】”开头，讲透动机并精准关联模型套路。
4. 分步排版（一行一个因果推导，换行符 \\n 分隔），末行必须用 ==...== 高亮核心结论。
5. 角度一律隐藏度数文字标签；按逆时针排列防反角（优角）；垂足直角标记高精度坐标防变形。
6. 原题已知的相等线段（SetDecoration 刻度线）与相等角（同色圆弧）必须在 Step 1 显性化标出。
7. 严禁角命名同义反复（如禁止写 ∠B = ∠ABC = 15°），全篇除题干特殊要求外统一三字母角记法。"""

DEFAULT_EXTRA_NOTE: str = "无，请完整覆盖题目所有小问，1:1还原原图朝向，凡有辅助线必须先讲清楚是怎么想到的"


def get_agents_spec() -> str:
    """
    读取并返回工作区下的 .antigravity/AGENTS.md 规范文本；若不存在则使用兜底规则。
    """
    if AGENTS_MD_PATH.exists():
        try:
            content = AGENTS_MD_PATH.read_text(encoding="utf-8").strip()
            if content:
                return content
        except Exception:
            pass
    return DEFAULT_TEACHING_RULES


def load_prompt_template(template_name: str) -> str:
    """
    从 prompts/<template_name>.md 热读取提词模板，并自动剥离顶部说明注释块。
    """
    fname = template_name if template_name.endswith(".md") else f"{template_name}.md"
    path = PROMPTS_DIR / fname
    if not path.exists():
        raise FileNotFoundError(f"提词模板文件不存在: {path}")
    raw = path.read_text(encoding="utf-8")
    cleaned = _LEADING_COMMENT_RE.sub("", raw, count=1).strip()
    return cleaned


def render_prompt_template(template_name: str, variables: Optional[Dict[str, str]] = None) -> str:
    """
    加载模板并执行安全的 {{KEY}} 占位符替换（不解析单花括号，完美兼容 JSON 与 LaTeX）。
    """
    text = load_prompt_template(template_name)
    if variables:
        for key, val in variables.items():
            text = text.replace("{{" + key + "}}", str(val))
    return text


# ==========================================
# 2. 各业务场景提词构造函数
# ==========================================
def build_transcription_prompt() -> str:
    """阶段 2：空间视觉与题设转录（图转文字）"""
    return render_prompt_template("transcription")


def build_reasoner_prompt(problem_description: str, extra_note: str = "") -> str:
    """阶段 3：基于图转文的深度证明与 GeoGebra 绘图架构"""
    note_content = extra_note.strip() if extra_note else DEFAULT_EXTRA_NOTE
    return render_prompt_template(
        "reasoner",
        {
            "PROBLEM_DESCRIPTION": problem_description,
            "EXTRA_NOTE": note_content,
            "AGENTS_RULES": get_agents_spec(),
            "JSON_SCHEMA": JSON_SCHEMA_TEMPLATE,
        },
    )


def build_strict_json_prompt(extra_note: str = "") -> str:
    """阶段 3（直连看图模式）：多模态直接看图解题与绘图架构"""
    note_content = extra_note.strip() if extra_note else DEFAULT_EXTRA_NOTE
    return render_prompt_template(
        "direct_solve",
        {
            "EXTRA_NOTE": note_content,
            "AGENTS_RULES": get_agents_spec(),
            "JSON_SCHEMA": JSON_SCHEMA_TEMPLATE,
        },
    )


def build_redraw_vector_prompt() -> str:
    """图形重绘：AI 矢量 SVG 重绘（横版 A4 PDF）"""
    return render_prompt_template("redraw_vector")


def build_redraw_crop_prompt() -> str:
    """图形重绘：原图高清裁切边界框定位（横版 A4 PDF）"""
    return render_prompt_template("redraw_crop")


def get_followup_export_template() -> str:
    """前端导出追问大模型题词模板（保留 {{...}} 占位符供前端按当前解题数据填充）"""
    return load_prompt_template("followup_export")
