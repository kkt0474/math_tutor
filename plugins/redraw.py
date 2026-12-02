#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
几何图形提取、重绘与横版 A4 PDF 生成引擎 (plugins/redraw.py)
============================================================
功能说明：
1. 支持双模式运行：
   - vector（AI 矢量重绘，默认）：调用后台配置的“图转文” Gemini 模型识别图片中的所有独立几何图形，
     直接重绘为纯白背景、线条规范的矢量 SVG，再无损排版至横版 A4 矢量 PDF；
   - crop（原图高清裁切）：调用同一 Gemini 视觉模型定位每个几何图形的精确边界框，
     使用 Pillow 裁切并执行去底灰、白底提纯、对比度增强与锐化，再排版至横版 A4 PDF；
2. 联动现有 TextIn 清洗插件：若用户勾选“清洗试卷”，先去除手写笔迹后再提取重绘；
3. 严格横版 A4 居中留白排版：
   - 纸张：横版 A4 (297mm × 210mm)；
   - 原则：图形按原始宽高比等比缩放，内接于页面正中占长宽各 50% 的区域 (148.5mm × 105mm)，
     上下左右四周各保留 ≥25% 的充足空白，方便学生向外延展画辅助线；
4. 多图分离输出：若题目包含多个图形，每个图形独立生成一个 PDF 文件。
"""

import base64
import hashlib
import io
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from reportlab.graphics import renderPDF
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas
from svglib.svglib import svg2rlg

from config import (
    DEFAULT_TRANSCRIPTION_MODEL_SLUG,
    UPLOADS_DIR,
    WORKSPACE_DIR,
    get_logger,
    get_model_id,
    load_app_config,
)
from plugins.registry import create_cleaner
from prompts import build_redraw_crop_prompt, build_redraw_vector_prompt
from utils import (
    agy_rpc,
    discover_local_antigravity_server,
    extract_json_from_text,
    optimize_image_bytes,
)

logger = get_logger()

END_MARKER = "===END_OF_REDRAW==="


def _call_gemini_vision_rpc(
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    timeout: int = 240,
    poll_interval: float = 1.5,
    cancel_check: Optional[Callable[[], bool]] = None,
    progress_tick: Optional[Callable[[float, str], None]] = None,
) -> str:
    """
    复用后台配置的“图转文” Gemini 模型 (DEFAULT_TRANSCRIPTION_MODEL_SLUG) 发起本地 RPC 视觉识别。
    """
    server_info = discover_local_antigravity_server()
    if not server_info:
        raise RuntimeError("未检测到本地 Antigravity 客户端，请保持客户端打开并登录。")

    chosen_slug = DEFAULT_TRANSCRIPTION_MODEL_SLUG
    plan_model = get_model_id(chosen_slug)
    cascade_id = None

    # 若图片过大先做无损视觉压缩，防止 RPC 传输缓慢
    opt_bytes, opt_mime = optimize_image_bytes(image_bytes, mime_type, max_bytes=1_500_000, max_dim=2000, quality=88)

    logger.info(
        "📐 [redraw] 发起 Gemini 视觉请求 | model=%s (%s) | img=%d bytes (%s)",
        chosen_slug,
        plan_model,
        len(opt_bytes),
        opt_mime,
    )

    try:
        start_res = agy_rpc(
            server_info,
            "StartCascade",
            {
                "source": "CORTEX_TRAJECTORY_SOURCE_CASCADE_CLIENT",
                "trajectoryType": "CORTEX_TRAJECTORY_TYPE_INTERACTIVE_CASCADE",
                "workspaceUris": [f"file://{WORKSPACE_DIR}"],
            },
        )
        cascade_id = start_res.get("cascadeId")
        if not cascade_id:
            raise RuntimeError(f"创建 Antigravity 视觉会话失败: {start_res}")

        b64_img = base64.b64encode(opt_bytes).decode("utf-8")
        agy_rpc(
            server_info,
            "SendUserCascadeMessage",
            {
                "cascadeId": cascade_id,
                "items": [{"text": prompt}],
                "media": [
                    {
                        "mimeType": opt_mime,
                        "inlineData": b64_img,
                        "description": "geometry_source.png",
                    }
                ],
                "blocking": False,
                "cascadeConfig": {
                    "plannerConfig": {
                        "planModel": plan_model,
                    }
                },
            },
            timeout=30,
        )

        start_time = time.time()
        final_text = ""
        last_candidate_text = ""
        last_sig = (0, 0, 0)
        stable_ticks = 0
        poll_count = 0

        terminal_statuses = {
            "CORTEX_STEP_STATUS_DONE",
            "DONE",
            "SUCCESS",
            "CORTEX_STEP_STATUS_COMPLETED",
            "COMPLETED",
            "CORTEX_STEP_STATUS_SUCCEEDED",
        }
        terminal_finishes = {
            "STOP",
            "FINISH_REASON_STOP",
            "END_TURN",
            "FINISH_REASON_END_TURN",
            "MAX_TOKENS",
            "FINISH_REASON_MAX_TOKENS",
        }

        while time.time() - start_time < timeout:
            if cancel_check and cancel_check():
                raise RuntimeError("用户已取消图形重绘")

            time.sleep(poll_interval)
            poll_count += 1
            elapsed = time.time() - start_time

            try:
                steps_res = agy_rpc(
                    server_info,
                    "GetCascadeTrajectorySteps",
                    {"cascadeId": cascade_id},
                    timeout=15,
                )
            except Exception as ep:
                logger.warning("⚠️ [redraw] Poll #%d RPC 异常: %s", poll_count, ep)
                continue

            steps = steps_res.get("steps", []) if steps_res else []
            latest_resp_text = ""
            latest_status = ""
            latest_finish_reason = ""
            total_think_len = 0

            for st in steps:
                st_type = st.get("type", "")
                status = st.get("status", "")
                pr = st.get("plannerResponse", {}) if isinstance(st.get("plannerResponse"), dict) else {}
                thinking_text = pr.get("thinking", "") or st.get("thinking", "")
                total_think_len += len(thinking_text)
                resp_text = pr.get("response", "") or st.get("content", "")
                if st_type in ("CORTEX_STEP_TYPE_PLANNER_RESPONSE", "PLANNER_RESPONSE") and resp_text.strip():
                    latest_resp_text = resp_text.strip()
                    latest_status = status
                    latest_finish_reason = pr.get("finishReason", "")

            if progress_tick:
                if latest_resp_text:
                    progress_tick(elapsed, f"AI 正在输出图形数据 ({len(latest_resp_text)} 字符)...")
                elif total_think_len > 0:
                    progress_tick(elapsed, f"AI 正在分析图形结构与坐标 ({int(elapsed)}s)...")
                else:
                    progress_tick(elapsed, f"等待视觉模型响应 ({int(elapsed)}s)...")

            if latest_resp_text:
                if END_MARKER in latest_resp_text:
                    final_text = latest_resp_text.replace(END_MARKER, "").strip()
                    break

                if latest_status in terminal_statuses and (
                    not latest_finish_reason or latest_finish_reason in terminal_finishes
                ):
                    final_text = latest_resp_text.replace(END_MARKER, "").strip()
                    break

                sig = (len(steps), total_think_len, len(latest_resp_text))
                is_generating = "GENERATING" in (latest_status or "").upper()
                max_stable = 30 if is_generating else 4
                if len(latest_resp_text) >= 40 and sig == last_sig:
                    stable_ticks += 1
                    if stable_ticks >= max_stable:
                        final_text = latest_resp_text.replace(END_MARKER, "").strip()
                        break
                else:
                    last_sig = sig
                    last_candidate_text = latest_resp_text
                    stable_ticks = 0

        if not final_text and last_candidate_text:
            final_text = last_candidate_text.replace(END_MARKER, "").strip()

        if not final_text:
            raise RuntimeError(f"视觉模型在 {timeout} 秒内未返回有效图形数据")

        return final_text
    finally:
        if cascade_id and server_info:
            try:
                agy_rpc(server_info, "DeleteCascadeTrajectory", {"cascadeId": cascade_id}, timeout=10)
            except Exception:
                pass


def _sanitize_svg(svg_str: str) -> str:
    """
    对大模型生成的 SVG 进行基本结构清洗与兜底修正，确保 svglib 与浏览器均可无错解析。
    """
    s = (svg_str or "").strip()
    # 剥离可能夹带的 markdown 代码块包裹
    if "```" in s:
        m = re.search(r"<svg[\s\S]*?</svg>", s, re.IGNORECASE)
        if m:
            s = m.group(0)
    else:
        m = re.search(r"<svg[\s\S]*?</svg>", s, re.IGNORECASE)
        if m:
            s = m.group(0)

    if not s.lower().startswith("<svg"):
        raise ValueError("未找到有效的 <svg> 标签")

    # 确保包含 xmlns
    if "xmlns=" not in s[:200]:
        s = re.sub(r"<svg\b", '<svg xmlns="http://www.w3.org/2000/svg"', s, count=1, flags=re.IGNORECASE)

    # 修复常见未转义的孤立 &
    s = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", s)

    # 校验 XML 合法性，并确保 width / height / viewBox 存在
    root = ET.fromstring(s.encode("utf-8"))
    vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    w_attr = root.attrib.get("width")
    h_attr = root.attrib.get("height")

    if vb and (not w_attr or not h_attr):
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) == 4:
            root.attrib["width"] = parts[2]
            root.attrib["height"] = parts[3]
    elif (w_attr and h_attr) and not vb:
        w_num = re.sub(r"[^0-9.]", "", w_attr) or "400"
        h_num = re.sub(r"[^0-9.]", "", h_attr) or "300"
        root.attrib["viewBox"] = f"0 0 {w_num} {h_num}"
    elif not vb and not w_attr and not h_attr:
        root.attrib["viewBox"] = "0 0 500 400"
        root.attrib["width"] = "500"
        root.attrib["height"] = "400"

    ET.register_namespace("", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="unicode")


def render_svg_to_a4_landscape_pdf(svg_str: str) -> bytes:
    """
    将矢量 SVG 无损渲染到横版 A4 PDF：
    - 纸张：横版 A4 (297mm × 210mm)
    - 排版：图形等比缩放内接于中心 50% × 50% 区域，上下左右各留白 ≥25%。
    """
    clean_svg = _sanitize_svg(svg_str)
    drawing = svg2rlg(io.BytesIO(clean_svg.encode("utf-8")))
    if drawing is None or not drawing.width or not drawing.height:
        raise ValueError("SVG 转换为矢量对象失败（宽高无效）")

    page_w, page_h = landscape(A4)
    # 中心 50% 长宽限制框
    max_w = page_w * 0.50
    max_h = page_h * 0.50

    scale = min(max_w / float(drawing.width), max_h / float(drawing.height))
    draw_w = float(drawing.width) * scale
    draw_h = float(drawing.height) * scale

    offset_x = (page_w - draw_w) / 2.0
    offset_y = (page_h - draw_h) / 2.0

    drawing.scale(scale, scale)
    drawing.width = draw_w
    drawing.height = draw_h

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(page_w, page_h))
    # 铺纯白底色
    c.setFillColorRGB(1, 1, 1)
    c.rect(0, 0, page_w, page_h, stroke=0, fill=1)
    renderPDF.draw(drawing, c, offset_x, offset_y)
    c.showPage()
    c.save()
    return buf.getvalue()


def enhance_cropped_figure(img: Image.Image) -> Image.Image:
    """
    对裁切出的试卷几何原图执行轻量级高清增强：
    1. 转为灰度，自动漂白纸张浅灰底色为纯白 (#FFFFFF)，压深黑色线条；
    2. 适度拉升对比度 + UnsharpMask 锐化边缘；
    3. 若分辨率偏低，使用 LANCZOS 高质量上采样，保证横版 A4 打印 300 DPI 清晰度。
    """
    gray = ImageOps.grayscale(img)

    # 统计亮度分布，对纸张灰底执行自适应白点提纯、黑线加深
    hist = gray.histogram()
    total_px = sum(hist) or 1

    # 找出 85% 分位作为纸张底色基准白点，5% 分位作为线条基准黑点
    acc = 0
    white_pt = 235
    black_pt = 40
    for i, count in enumerate(hist):
        acc += count
        if acc >= total_px * 0.03 and black_pt == 40:
            black_pt = min(i, 120)
        if acc >= total_px * 0.78:
            white_pt = max(i, 160)
            break

    # 线性色阶映射，把 >= white_pt 的灰底完全漂白为 255，压暗线条
    span = max(white_pt - black_pt, 30)
    lut = []
    for v in range(256):
        if v >= white_pt:
            lut.append(255)
        elif v <= black_pt:
            lut.append(0)
        else:
            norm = (v - black_pt) / span
            # 轻微 gamma 提亮浅灰噪点，保留深色线条抗锯齿过渡
            val = int(round((norm ** 0.85) * 255))
            lut.append(max(0, min(255, val)))

    cleaned = gray.point(lut)

    # 若原图裁切尺寸偏小，按 LANCZOS 放大到适合 300 DPI 打印的清晰度（目标长边约 1800px）
    w, h = cleaned.size
    max_side = max(w, h)
    if max_side < 1600:
        scale_up = min(3.0, 1800.0 / max(max_side, 1))
        new_w = max(1, int(round(w * scale_up)))
        new_h = max(1, int(round(h * scale_up)))
        cleaned = cleaned.resize((new_w, new_h), Image.Resampling.LANCZOS)

    # 对比度微调 + 边缘锐化
    cleaned = ImageEnhance.Contrast(cleaned).enhance(1.25)
    cleaned = cleaned.filter(ImageFilter.UnsharpMask(radius=1.4, percent=135, threshold=4))

    return cleaned.convert("RGB")


def render_image_to_a4_landscape_pdf(img: Image.Image) -> bytes:
    """
    将高清增强后的几何位图居中排版到横版 A4 PDF：
    - 纸张：横版 A4 (297mm × 210mm)
    - 排版：图形等比缩放内接于中心 50% × 50% 区域，上下左右各留白 ≥25%。
    """
    page_w, page_h = landscape(A4)
    max_w = page_w * 0.50
    max_h = page_h * 0.50

    img_w, img_h = img.size
    scale = min(max_w / float(img_w), max_h / float(img_h))
    draw_w = float(img_w) * scale
    draw_h = float(img_h) * scale

    offset_x = (page_w - draw_w) / 2.0
    offset_y = (page_h - draw_h) / 2.0

    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG", optimize=True)
    img_buf.seek(0)

    pdf_buf = io.BytesIO()
    c = rl_canvas.Canvas(pdf_buf, pagesize=(page_w, page_h))
    c.setFillColorRGB(1, 1, 1)
    c.rect(0, 0, page_w, page_h, stroke=0, fill=1)
    c.drawImage(ImageReader(img_buf), offset_x, offset_y, width=draw_w, height=draw_h, preserveAspectRatio=True, mask="auto")
    c.showPage()
    c.save()
    return pdf_buf.getvalue()


def _sanitize_label_for_filename(label: str, idx: int) -> str:
    clean = re.sub(r'[\\/:*?"<>|\s]+', "", (label or "").strip())
    return clean if clean else f"图{idx + 1}"


def run_figure_redraw(
    image_bytes: bytes,
    mime_type: str = "image/png",
    mode: str = "vector",
    enable_cleaning: bool = False,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """
    执行完整图形提取、重绘与横版 A4 PDF 生成流水线。
    返回结构：
    {
      "mode": "vector" | "crop",
      "cleaned": bool,
      "elapsed": float,
      "figures": [
        {
          "index": 0,
          "label": "图1",
          "filename": "几何重绘_20261202_1540_图1.pdf",
          "pdfBytes": b"...",
          "previewDataUrl": "data:image/svg+xml;base64,..." | "data:image/png;base64,..."
        }
      ]
    }
    """
    def report(pct: int, msg: str):
        if cancel_check and cancel_check():
            raise RuntimeError("用户已取消图形重绘")
        if progress_cb:
            try:
                progress_cb(max(0, min(100, int(pct))), msg)
            except Exception:
                pass

    t0 = time.time()
    mode = "crop" if mode == "crop" else "vector"
    img_hash = hashlib.sha256(image_bytes).hexdigest()[:16]
    working_bytes = image_bytes
    working_mime = mime_type

    report(5, "正在准备题目图片...")

    # 阶段 1：若勾选清洗试卷，先调用 TextIn 去手写（复用已有缓存）
    if enable_cleaning:
        report(10, "正在调用 TextIn 清洗试卷手写笔迹...")
        cache_clean_path = UPLOADS_DIR / f"cache_{img_hash}_clean.png"
        cfg = load_app_config()
        enable_cache = bool(cfg.get("pipeline", {}).get("enable_stage_cache", True))
        if enable_cache and cache_clean_path.exists() and cache_clean_path.stat().st_size > 100:
            working_bytes = cache_clean_path.read_bytes()
            working_mime = "image/png"
            logger.info("⚡ [redraw] 命中 TextIn 清洗缓存: %s", cache_clean_path.name)
            report(22, "已复用试卷清洗底图，准备识别几何图形...")
        else:
            cleaner_name = cfg.get("pipeline", {}).get("cleaner_provider", "textin")
            cleaner_cfg = cfg.get("cleaner", {}).get(cleaner_name, {})
            cleaner = create_cleaner(cleaner_name, cleaner_cfg)
            working_bytes = cleaner.clean(image_bytes, mime_type=mime_type)
            working_mime = "image/png"
            try:
                cache_clean_path.write_bytes(working_bytes)
            except Exception:
                pass
            report(22, "试卷手写笔迹已清洗完毕，准备识别几何图形...")
    else:
        report(18, "已跳过试卷清洗，准备识别几何图形...")

    # 阶段 2：调用后台配置的“图转文” Gemini 模型提取图形（热读取 prompts/redraw_*.md）
    if mode == "vector":
        report(25, "正在调用视觉模型识别并矢量重绘几何图形...")
        prompt = build_redraw_vector_prompt()
    else:
        report(25, "正在调用视觉模型精确定位几何图形区域...")
        prompt = build_redraw_crop_prompt()

    def _on_tick(elapsed_sec: float, tick_msg: str):
        # 25% -> 65% 平滑推进
        dynamic_pct = min(64, 25 + int(elapsed_sec * 1.4))
        report(dynamic_pct, tick_msg)

    raw_response = _call_gemini_vision_rpc(
        image_bytes=working_bytes,
        mime_type=working_mime,
        prompt=prompt,
        timeout=240,
        poll_interval=1.5,
        cancel_check=cancel_check,
        progress_tick=_on_tick,
    )

    report(68, "正在解析视觉模型返回的图形数据...")
    parsed = extract_json_from_text(raw_response)
    figures_raw: List[Dict[str, Any]] = []
    if isinstance(parsed, dict) and isinstance(parsed.get("figures"), list):
        figures_raw = [f for f in parsed["figures"] if isinstance(f, dict)]
    elif isinstance(parsed, list):
        figures_raw = [f for f in parsed if isinstance(f, dict)]

    if not figures_raw:
        raise RuntimeError("未能从图片中识别出独立的几何图形，请确认上传图片清晰包含几何图。")

    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    total_figs = len(figures_raw)
    results: List[Dict[str, Any]] = []

    # 阶段 3：逐图渲染横版 A4 居中留白 PDF
    src_pil: Optional[Image.Image] = None
    if mode == "crop":
        src_pil = Image.open(io.BytesIO(working_bytes))
        src_pil = ImageOps.exif_transpose(src_pil).convert("RGB")

    for idx, item in enumerate(figures_raw):
        if cancel_check and cancel_check():
            raise RuntimeError("用户已取消图形重绘")

        label = str(item.get("label") or f"图{idx + 1}").strip() or f"图{idx + 1}"
        safe_label = _sanitize_label_for_filename(label, idx)
        mode_tag = "矢量重绘" if mode == "vector" else "高清裁切"
        filename = f"几何{mode_tag}_{ts_tag}_{safe_label}.pdf"

        step_pct = 70 + int(((idx + 0.5) / max(total_figs, 1)) * 25)
        report(step_pct, f"正在排版生成 {label} ({idx + 1}/{total_figs}) 的横版 A4 PDF...")

        if mode == "vector":
            svg_code = str(item.get("svg") or "").strip()
            if not svg_code:
                raise RuntimeError(f"视觉模型未输出 {label} 的有效 SVG 图形代码")
            clean_svg = _sanitize_svg(svg_code)
            pdf_bytes = render_svg_to_a4_landscape_pdf(clean_svg)
            preview_b64 = base64.b64encode(clean_svg.encode("utf-8")).decode("ascii")
            preview_url = f"data:image/svg+xml;base64,{preview_b64}"
        else:
            assert src_pil is not None
            box = item.get("box_2d")
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                raise RuntimeError(f"视觉模型返回的 {label} 坐标框格式无效: {box}")
            ymin, xmin, ymax, xmax = [float(v) for v in box]
            # 兼容 0~1 小数或 0~1000 归一化坐标
            if max(ymin, xmin, ymax, xmax) <= 1.0:
                ymin, xmin, ymax, xmax = ymin * 1000, xmin * 1000, ymax * 1000, xmax * 1000

            img_w, img_h = src_pil.size
            # 向外安全扩展 2% 边距，避免裁切到边缘顶点字母
            pad_x = max(6, int(img_w * 0.02))
            pad_y = max(6, int(img_h * 0.02))
            left = max(0, int(round((xmin / 1000.0) * img_w)) - pad_x)
            top = max(0, int(round((ymin / 1000.0) * img_h)) - pad_y)
            right = min(img_w, int(round((xmax / 1000.0) * img_w)) + pad_x)
            bottom = min(img_h, int(round((ymax / 1000.0) * img_h)) + pad_y)

            if right - left < 20 or bottom - top < 20:
                raise RuntimeError(f"{label} 裁切区域过小 ({left},{top},{right},{bottom})")

            cropped = src_pil.crop((left, top, right, bottom))
            enhanced = enhance_cropped_figure(cropped)
            pdf_bytes = render_image_to_a4_landscape_pdf(enhanced)

            prev_buf = io.BytesIO()
            enhanced.save(prev_buf, format="PNG", optimize=True)
            preview_b64 = base64.b64encode(prev_buf.getvalue()).decode("ascii")
            preview_url = f"data:image/png;base64,{preview_b64}"

        results.append({
            "index": idx,
            "label": label,
            "filename": filename,
            "pdfBytes": pdf_bytes,
            "sizeBytes": len(pdf_bytes),
            "previewDataUrl": preview_url,
        })

    elapsed = round(time.time() - t0, 2)
    report(100, f"已完成 {total_figs} 个几何图形的横版 A4 PDF 生成（耗时 {elapsed}s）！")
    logger.info(
        "🎉 [redraw] 图形重绘完成 | mode=%s | clean=%s | figures=%d | elapsed=%ss",
        mode,
        enable_cleaning,
        total_figs,
        elapsed,
    )
    return {
        "mode": mode,
        "cleaned": enable_cleaning,
        "elapsed": elapsed,
        "figures": results,
    }
