"""
将 HTML 战报卡片渲染为 PNG。
优先使用本机 Edge/Chrome 的 headless screenshot，无需额外 Node/Playwright 依赖。
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def find_browser() -> str | None:
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for item in candidates:
        if item and Path(item).exists():
            return str(item)
    return None


def render_html_to_png(html_path: str, png_path: str, width: int = 1080, height: int = 1920) -> bool:

    browser = find_browser()
    if not browser:
        print("[WARN] 未找到 Edge/Chrome，已跳过 PNG 渲染，仅保留 HTML 卡片")
        return False

    html_abs = Path(html_path).resolve()
    png_abs = Path(png_path).resolve()
    png_abs.parent.mkdir(parents=True, exist_ok=True)

    url = html_abs.as_uri()
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        f"--screenshot={str(png_abs)}",
        url,
    ]

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=40)
    except subprocess.CalledProcessError as e:
        print(f"[WARN] 浏览器截图失败：{e.stderr or e}")
        return False
    except Exception as e:
        print(f"[WARN] 浏览器截图异常：{e}")
        return False

    ok = png_abs.exists() and png_abs.stat().st_size > 0
    if ok:
        print(f"[OK] 战报长图已生成: {png_abs}")
    return ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render report card HTML to PNG")
    parser.add_argument("html", help="HTML 文件路径")
    parser.add_argument("png", help="输出 PNG 路径")
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)

    args = parser.parse_args()

    ok = render_html_to_png(args.html, args.png, args.width, args.height)
    sys.exit(0 if ok else 1)
