"""
Playwright + Chrome Automation Worker for Gemini Video Generation.
Automates https://gemini.google.com/app using a persistent Chrome profile
and downloads generated .mp4 videos into videos/.
"""

import argparse
import json
import re
import sys
import time
import traceback
from pathlib import Path


def write_progress(progress_file, status, percent, stage, detail="", **extra):
    if not progress_file:
        return
    payload = {
        "status": status,
        "percent": int(percent),
        "stage": stage,
        "detail": detail,
        **extra,
    }
    try:
        tmp = Path(progress_file).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(progress_file)
    except Exception:
        pass


def release_profile_lock(profile_dir):
    """Terminate any lingering Chrome process specifically using this dedicated gemini_chrome_profile."""
    import subprocess
    profile_norm = str(Path(profile_dir).resolve()).replace("'", "''")
    ps_cmd = (
        f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        f"Where-Object {{ $_.CommandLine -like '*{profile_norm}*' }} | "
        f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            timeout=8,
        )
        time.sleep(0.6)
    except Exception:
        pass


def launch_context(playwright, profile_dir, headless=False):
    profile_path = Path(profile_dir)
    profile_path.mkdir(parents=True, exist_ok=True)
    release_profile_lock(profile_path)
    common_kwargs = {
        "user_data_dir": str(profile_path),
        "headless": headless,
        "accept_downloads": True,
        "chromium_sandbox": True,
        "ignore_default_args": ["--no-sandbox", "--enable-automation"],
        "viewport": {"width": 1280, "height": 860},
        "args": [
            "--disable-background-mode",
            "--no-first-run",
            "--no-default-browser-check",
        ],
    }
    try:
        return playwright.chromium.launch_persistent_context(channel="chrome", **common_kwargs)
    except Exception as chrome_err:
        msg = str(chrome_err)
        if "ProcessSingleton" in msg or "already in use" in msg.lower() or "exitCode=21" in msg:
            raise RuntimeError(
                "Gemini Chrome profile was locked by another Chrome instance. Please close any Gemini Login Chrome window and retry."
            ) from chrome_err
        try:
            return playwright.chromium.launch_persistent_context(**common_kwargs)
        except Exception as fallback_err:
            raise RuntimeError(f"Could not launch Chrome for Gemini automation: {chrome_err}") from fallback_err


def run_login_mode(args):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = launch_context(p, args.profile_dir, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(args.gemini_url, wait_until="domcontentloaded", timeout=60000)
        print("[GeminiLogin] Browser opened. Sign in to Google and close the window when done.")
        try:
            while len(ctx.pages) > 0:
                time.sleep(0.8)
        except Exception:
            pass
        try:
            ctx.close()
        except Exception:
            pass


def has_captcha_or_login_wall(page):
    url = (page.url or "").lower()
    if "accounts.google.com" in url or "signin" in url:
        return "login"
    try:
        body_text = (page.locator("body").inner_text(timeout=2000) or "").lower()
        if "verify it's you" in body_text or "unusual traffic" in body_text or "i'm not a robot" in body_text:
            return "captcha"
    except Exception:
        pass
    return None


def find_prompt_box(page):
    selectors = [
        'rich-textarea div[contenteditable="true"]',
        'div[contenteditable="true"][role="textbox"]',
        'textarea[aria-label*="Enter a prompt" i]',
        'textarea',
    ]
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if loc.count() > 0 and loc.is_visible(timeout=1500):
                return loc
        except Exception:
            continue
    return None


def select_create_videos_mode(page):
    """Click 'Tools' -> 'Create videos' in the Gemini prompt bar if available (non-fatal)."""
    try:
        # Check if Create videos chip is already active
        active_chip = page.locator('button:has-text("Create videos"), [aria-label*="Create videos" i]').first
        if active_chip.count() > 0 and active_chip.is_visible(timeout=800):
            return True

        tools_selectors = [
            'button:has-text("Tools")',
            'button[aria-label*="Tools" i]',
        ]
        tools_clicked = False
        for sel in tools_selectors:
            btn = page.locator(sel).first
            try:
                if btn.count() > 0 and btn.is_visible(timeout=1200):
                    btn.click()
                    tools_clicked = True
                    time.sleep(0.6)
                    break
            except Exception:
                continue

        if not tools_clicked:
            return False

        video_selectors = [
            '[role="menuitem"]:has-text("Create videos")',
            'button:has-text("Create videos")',
            '[role="option"]:has-text("Create videos")',
            '[role="menuitem"]:has-text("Videos")',
        ]
        for sel in video_selectors:
            v_btn = page.locator(sel).first
            try:
                if v_btn.count() > 0 and v_btn.is_visible(timeout=1200):
                    v_btn.click()
                    time.sleep(0.6)
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def upload_image_to_gemini(page, image_path):
    if not image_path or not Path(image_path).exists():
        return False

    # Try direct hidden file input first
    file_input = page.locator('input[type="file"]').first
    if file_input.count() > 0:
        try:
            file_input.set_input_files(str(image_path))
            time.sleep(1.2)
            return True
        except Exception:
            pass

    # Fallback: click upload / '+' button and handle file chooser
    upload_btns = [
        'button[aria-label*="Upload" i]',
        'button[aria-label*="Add file" i]',
        'button[aria-label*="Open upload" i]',
        'button[mattooltip*="Add" i]',
    ]
    for sel in upload_btns:
        btn = page.locator(sel).first
        try:
            if btn.count() > 0 and btn.is_visible(timeout=1500):
                with page.expect_file_chooser(timeout=5000) as fc_info:
                    btn.click()
                fc = fc_info.value
                fc.set_files(str(image_path))
                time.sleep(1.5)
                return True
        except Exception:
            continue
    return False


def detect_gemini_capacity_or_refusal(page):
    """Detect server-side capacity/limit messages from Gemini so we fail fast instead of waiting 360s."""
    capacity_phrases = (
        "unusually high traffic right now",
        "at full capacity",
        "reached your video generation limit",
        "reached your daily limit",
        "as soon as your limit resets",
        "check your usage in settings",
        "i can create more videos",
        "can't generate videos right now",
        "unable to generate a video",
    )
    try:
        # Inspect only the last few model response blocks to avoid scanning unrelated page text
        responses = page.locator("model-response, message-content, .model-response-text").all()
        for el in reversed(responses[-3:]):
            txt = (el.inner_text(timeout=800) or "").strip()
            low = txt.lower()
            for phrase in capacity_phrases:
                if phrase in low:
                    return txt[:240]
    except Exception:
        pass
    return None


def wait_and_download_video(page, output_path, timeout_sec, progress_file, base_pct, span_pct, label):
    start_ts = time.time()
    seen_videos = set()
    try:
        for el in page.locator("video").all():
            s = el.get_attribute("src") or ""
            if s:
                seen_videos.add(s)
    except Exception:
        pass

    while time.time() - start_ts < timeout_sec:
        elapsed = int(time.time() - start_ts)
        frac = min(0.95, elapsed / max(30, timeout_sec))
        write_progress(
            progress_file,
            "running",
            base_pct + int(span_pct * frac),
            f"Waiting for Gemini video ({elapsed}s)...",
            label,
        )

        gate = has_captcha_or_login_wall(page)
        if gate == "captcha":
            raise RuntimeError("Google displayed a verification/CAPTCHA check in Chrome. Complete it manually and retry.")
        if gate == "login":
            raise RuntimeError("Google login required. Click 'Open Gemini Login' to sign in first.")

        capacity_msg = detect_gemini_capacity_or_refusal(page)
        if capacity_msg:
            raise RuntimeError(f"Gemini capacity/limit reached: {capacity_msg}")

        # 1. Check for a newly rendered <video> element or <video><source>
        try:
            videos = page.locator("video").all()
            for v in reversed(videos):
                src = v.get_attribute("src") or ""
                if not src:
                    src_el = v.locator("source").first
                    if src_el.count() > 0:
                        src = src_el.get_attribute("src") or ""
                if src and src not in seen_videos and (src.startswith("http") or src.startswith("blob:")):
                    if src.startswith("http"):
                        resp = page.context.request.get(src, timeout=60000)
                        if resp.ok:
                            Path(output_path).write_bytes(resp.body())
                            return True
                    else:
                        # Fetch blob: URL inside page context as base64
                        b64_data = page.evaluate(
                            """async (blobUrl) => {
                                const res = await fetch(blobUrl);
                                const buf = await res.arrayBuffer();
                                const bytes = new Uint8Array(buf);
                                let bin = '';
                                for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
                                return btoa(bin);
                            }""",
                            src,
                        )
                        if b64_data:
                            import base64
                            Path(output_path).write_bytes(base64.b64decode(b64_data))
                            return True
        except Exception:
            pass

        # 2. Check for an explicit Download video button
        try:
            dl_btn = page.locator('button[aria-label*="Download video" i], a[download][href*="video"]').last
            if dl_btn.count() > 0 and dl_btn.is_visible(timeout=500):
                with page.expect_download(timeout=30000) as dl_info:
                    dl_btn.click()
                dl_info.value.save_as(str(output_path))
                return True
        except Exception:
            pass

        time.sleep(3.0)

    raise TimeoutError(f"Timed out after {timeout_sec}s waiting for Gemini video output.")


def run_generate_mode(args):
    from playwright.sync_api import sync_playwright

    job = json.loads(Path(args.job_file).read_text(encoding="utf-8"))
    items = job.get("items") or []
    videos_dir = Path(job["videosDir"])
    videos_dir.mkdir(parents=True, exist_ok=True)
    profile_dirs = [str(d) for d in (job.get("profileDirs") or [args.profile_dir]) if str(d).strip()]
    if not profile_dirs:
        profile_dirs = [args.profile_dir]
    prompt_prefix = str(job.get("promptPrefix") or "").strip()
    animation_style = str(job.get("animationStyle") or "").strip()
    headless = bool(job.get("headless", False))
    timeout_sec = int(args.timeout_seconds or 360)

    completed_videos = []
    completed_item_ids = []

    with sync_playwright() as p:
        ctx = None
        active_profile_dir = None
        try:
            total = max(1, len(items))

            for idx, item in enumerate(items, start=1):
                target_profile_dir = profile_dirs[(idx - 1) % len(profile_dirs)]
                profile_label = Path(target_profile_dir).name
                if ctx is None or active_profile_dir != target_profile_dir:
                    if ctx is not None:
                        try:
                            ctx.close()
                        except Exception:
                            pass
                        ctx = None
                    write_progress(args.progress_file, "running", 5, f"Opening Chrome ({profile_label})...")
                    ctx = launch_context(p, target_profile_dir, headless=headless)
                    active_profile_dir = target_profile_dir

                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                base_pct = int(((idx - 1) / total) * 90) + 5
                span_pct = max(10, int(90 / total))
                title = str(item.get("title") or f"item_{idx}")

                write_progress(
                    args.progress_file,
                    "running",
                    base_pct,
                    f"({idx}/{total}) [{profile_label}] Opening Gemini for \"{title}\"...",
                    args.gemini_url,
                    completedItemIds=completed_item_ids,
                    videos=completed_videos,
                )
                page.goto(args.gemini_url, wait_until="domcontentloaded", timeout=60000)
                time.sleep(2.5)

                gate = has_captcha_or_login_wall(page)
                if gate == "login":
                    if headless:
                        raise RuntimeError("Google login required. Click 'Open Gemini Login' first.")
                    write_progress(args.progress_file, "running", base_pct, "Waiting for Google sign-in in Chrome window...", title)
                    deadline = time.time() + 180
                    while time.time() < deadline and has_captcha_or_login_wall(page) == "login":
                        time.sleep(2)
                    if has_captcha_or_login_wall(page) == "login":
                        raise RuntimeError("Timed out waiting for Google sign-in.")
                elif gate == "captcha":
                    raise RuntimeError("Google displayed a verification/CAPTCHA check. Please complete it in Chrome and retry.")

                prompt_box = find_prompt_box(page)
                if prompt_box is None:
                    raise RuntimeError("Could not locate Gemini prompt input box. Ensure you are signed in to gemini.google.com/app.")

                write_progress(args.progress_file, "running", base_pct + 1, f"({idx}/{total}) Enabling 'Create videos' mode...")
                select_create_videos_mode(page)

                if item.get("imagePath"):
                    write_progress(args.progress_file, "running", base_pct + 2, f"({idx}/{total}) Uploading image for \"{title}\"...")
                    upload_image_to_gemini(page, item["imagePath"])

                raw_text = str(item.get("text") or "").strip()
                parts = [p for p in (prompt_prefix, raw_text, animation_style) if p]
                full_prompt = " ".join(parts) if parts else "Generate a smooth cinematic video from this image."

                prompt_box.click()
                prompt_box.fill(full_prompt)
                time.sleep(0.5)

                send_btn = page.locator('button[aria-label*="Send" i]').first
                if send_btn.count() > 0 and send_btn.is_visible(timeout=1500):
                    send_btn.click()
                else:
                    prompt_box.press("Enter")

                safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_") or f"video_{idx}"
                ts = time.strftime("%Y%m%d_%H%M%S")
                out_file = videos_dir / f"{safe_stem}_{ts}.mp4"

                wait_and_download_video(
                    page,
                    out_file,
                    timeout_sec,
                    args.progress_file,
                    base_pct + 3,
                    max(5, span_pct - 5),
                    title,
                )

                meta = {
                    "filename": out_file.name,
                    "title": title,
                    "sourceItemId": item.get("id") or "",
                    "prompt": full_prompt,
                    "createdAt": int(time.time() * 1000),
                }
                out_file.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
                completed_videos.append({
                    **meta,
                    "url": f"/videos/{out_file.name}",
                    "size": out_file.stat().st_size,
                })
                if item.get("id"):
                    completed_item_ids.append(item["id"])

            write_progress(
                args.progress_file,
                "done",
                100,
                f"Completed {len(completed_videos)} video(s)!",
                completed_videos[-1]["filename"] if completed_videos else "",
                completedItemIds=completed_item_ids,
                videos=completed_videos,
            )
        finally:
            if ctx is not None:
                try:
                    ctx.close()
                except Exception:
                    pass


def main():
    parser = argparse.ArgumentParser(description="Gemini Video Playwright Worker")
    parser.add_argument("--mode", choices=["login", "generate"], required=True)
    parser.add_argument("--profile-dir", required=True)
    parser.add_argument("--gemini-url", default="https://gemini.google.com/app")
    parser.add_argument("--job-file", default="")
    parser.add_argument("--progress-file", default="")
    parser.add_argument("--timeout-seconds", type=int, default=360)
    args = parser.parse_args()

    try:
        if args.mode == "login":
            run_login_mode(args)
        else:
            run_generate_mode(args)
    except Exception as e:
        traceback.print_exc()
        write_progress(args.progress_file, "error", 0, "Gemini video generation failed", str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
