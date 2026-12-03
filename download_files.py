import argparse
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from urllib.parse import unquote, urljoin, urlparse, urlsplit, urlunsplit

import psutil
import pyautogui
import pyperclip
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


PAGE_URL = "https://beta.lmfdb.org/data/riemann-zeta-zeros/"
DOWNLOAD_DIR = Path("./downloads").resolve()
DONE_FILE = DOWNLOAD_DIR / "done.txt"
WORK_DIR = DOWNLOAD_DIR / ".work"

MAX_WORKERS = 7
DOWNLOAD_TIMEOUT = 20*120
RETRY_DELAY = 5

stop_event = Event()
drivers_lock = Lock()
drivers = {}
done_file_lock = Lock()
progress_lock = Lock()
progress = {"completed": 0, "total": 0}


def parse_args():
    parser = argparse.ArgumentParser(
        description="并行下载页面链接，支持列表文件、续传和失败重试。"
    )
    parser.add_argument(
        "--list-file",
        default="download_list.txt",
        help="下载列表路径；默认检查当前目录下的 download_list.txt",
    )
    return parser.parse_args()


def force_kill_driver(driver):
    """强制结束该 WebDriver 启动的 Chrome/ChromeDriver 进程树。"""
    try:
        process = getattr(driver.service, "process", None)
        root_pid = getattr(process, "pid", None)
        if not root_pid:
            return

        root = psutil.Process(root_pid)
        children = root.children(recursive=True)
        processes = children + [root]

        for child in reversed(processes):
            try:
                child.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        _, alive = psutil.wait_procs(processes, timeout=2)
        for child in alive:
            try:
                child.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except psutil.NoSuchProcess:
        pass
    except Exception as exc:
        print(f"强制结束浏览器进程时发生错误：{exc}", flush=True)


def create_driver():
    """启动一个可见的 Chrome 浏览器，并登记实例。"""
    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    options.add_experimental_option(
        "prefs",
        {
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
        },
    )

    # 不添加 --headless，浏览器窗口会显示。
    driver = webdriver.Chrome(options=options)

    with drivers_lock:
        if stop_event.is_set():
            force_kill_driver(driver)
            raise InterruptedError("程序正在停止")
        drivers[id(driver)] = driver

    return driver


def close_driver(driver):
    """移除并关闭浏览器；停止时强制结束进程树。"""
    with drivers_lock:
        registered = drivers.pop(id(driver), None)

    if registered is None:
        return

    if stop_event.is_set():
        force_kill_driver(driver)
    else:
        try:
            driver.quit()
        except Exception:
            force_kill_driver(driver)


def close_all_drivers(force=False):
    """关闭当前登记的所有浏览器。"""
    with drivers_lock:
        current_drivers = list(drivers.values())
        drivers.clear()

    for driver in current_drivers:
        if force or stop_event.is_set():
            force_kill_driver(driver)
        else:
            try:
                driver.quit()
            except Exception:
                force_kill_driver(driver)


def load_done_urls():
    if not DONE_FILE.exists():
        return set()

    with DONE_FILE.open("r", encoding="utf-8") as file:
        return {line.strip() for line in file if line.strip()}


def load_download_list(list_file):
    """读取列表，不限制文件扩展名。"""
    path = Path(list_file).expanduser().resolve()
    entries = []

    with path.open("r", encoding="utf-8-sig") as file:
        for line in file:
            entry = line.strip()
            if entry and not entry.startswith("#") and entry not in entries:
                entries.append(entry)

    if not entries:
        raise ValueError(f"下载列表为空：{path}")

    return entries


def find_page_links(driver):
    """搜索页面链接并逐个输出 URL。"""
    WebDriverWait(driver, 30).until(
        EC.presence_of_all_elements_located((By.CSS_SELECTOR, "a[href]"))
    )

    links = []
    seen = set()

    for element in driver.find_elements(By.CSS_SELECTOR, "a[href]"):
        href = element.get_attribute("href")
        if href and href not in seen:
            links.append(href)
            seen.add(href)
            print(f"找到链接：{href}", flush=True)

    print(f"页面搜索完成，共找到 {len(links)} 个链接。", flush=True)
    return links


def search_page_for_links():
    """列表文件不存在时，从目标页面搜索下载链接。"""
    driver = create_driver()
    try:
        driver.get(PAGE_URL)
        return find_page_links(driver)
    finally:
        close_driver(driver)


def resolve_target_url(target):
    """将完整 URL 或相对路径转换为绝对 URL；纯文件名返回 None。"""
    parsed = urlparse(target)
    if parsed.scheme and parsed.netloc:
        return target

    if "/" in target or "\\" in target:
        return urljoin(PAGE_URL, target.replace("\\", "/"))

    return None


def parent_page_url(target_url):
    """取得目标 URL 所在的上层目录页面。"""
    parsed = urlsplit(target_url)
    parent_path = parsed.path.rsplit("/", 1)[0] + "/"
    return urlunsplit((parsed.scheme, parsed.netloc, parent_path, "", ""))


def page_url_for_target(target, from_list_file):
    """列表中的 URL/相对路径先打开其上层目录页面。"""
    if from_list_file:
        target_url = resolve_target_url(target)
        if target_url:
            return parent_page_url(target_url)
    return PAGE_URL


def target_is_done(target, done_urls):
    target_url = resolve_target_url(target)

    if target_url:
        return target_url in done_urls

    filename = Path(target).name.casefold()
    return any(
        Path(urlparse(done_url).path).name.casefold() == filename
        for done_url in done_urls
    )


def locate_page_link(driver, target):
    """在当前页面中查找列表目标或搜索结果对应的链接。"""
    expected_url = resolve_target_url(target)

    if expected_url:
        expected_filename = None
    else:
        expected_filename = Path(target).name.casefold()

    matches = []
    for element in driver.find_elements(By.CSS_SELECTOR, "a[href]"):
        href = element.get_attribute("href")
        if not href:
            continue

        if expected_url:
            if href == expected_url:
                matches.append(element)
        elif Path(urlparse(href).path).name.casefold() == expected_filename:
            matches.append(element)

    if not matches:
        raise RuntimeError(f"当前页面没有找到目标链接：{target}")
    if len(matches) > 1:
        raise RuntimeError(
            f"目标匹配到多个链接，请在列表中填写完整 URL：{target}"
        )

    return matches[0]


def unique_destination(filename, directory=DOWNLOAD_DIR):
    """生成不覆盖已有文件的目标路径。"""
    destination = directory / filename
    counter = 1

    while destination.exists():
        original = Path(filename)
        destination = directory / (
            f"{original.stem}_{counter}{original.suffix}"
        )
        counter += 1

    return destination


def find_stable_download(download_dir, stable_seconds=1.5):
    """若常规下载文件已经完成且大小稳定，返回该文件，否则返回 None。"""
    partial_files = list(download_dir.glob("*.crdownload"))
    candidates = [
        path
        for path in download_dir.iterdir()
        if path.is_file() and not path.name.endswith(".crdownload")
    ]

    if partial_files or not candidates:
        return None

    candidate = max(candidates, key=lambda path: path.stat().st_mtime)
    size = candidate.stat().st_size
    now = time.monotonic()

    state = getattr(find_stable_download, "_state", {})
    previous = state.get(str(download_dir))

    if previous and previous[0] == candidate.name and previous[1] == size:
        if now - previous[2] >= stable_seconds:
            return candidate
    else:
        state[str(download_dir)] = (candidate.name, size, now)
        find_stable_download._state = state

    return None


def wait_for_download_or_page(driver, task_dir, timeout):
    """
    等待两种结果之一：
    - 浏览器常规下载完成；
    - 点击后打开了文件内容页面。
    """
    deadline = time.monotonic() + timeout
    initial_handles = set(driver.window_handles)
    initial_url = driver.current_url

    while time.monotonic() < deadline:
        if stop_event.is_set():
            raise InterruptedError("收到停止信号")

        downloaded = find_stable_download(task_dir)
        if downloaded:
            return "download", downloaded

        try:
            handles = set(driver.window_handles)
            new_handles = handles - initial_handles

            if new_handles:
                driver.switch_to.window(next(iter(new_handles)))
                return "opened_page", None

            current_url = driver.current_url
            if current_url != initial_url:
                return "opened_page", None
        except Exception:
            # 页面正在跳转时，下一轮继续检查。
            pass

        time.sleep(0.5)

    raise TimeoutError(
        f"{timeout} 秒内既没有检测到下载完成，也没有检测到页面打开"
    )


def save_opened_page_as(driver, task_dir, target, actual_href, timeout):
    """
    对点击后直接打开的页面执行浏览器“另存为”。

    依赖可见桌面环境和 pyautogui/pyperclip；另存为对话框中会输入目标路径。
    """
    parsed = urlparse(actual_href)
    filename = unquote(Path(parsed.path).name)

    if not filename:
        filename = Path(target).name or "page_content.html"

    save_path = unique_destination(filename, task_dir)

    # 等待新页面加载完成后触发系统“另存为”对话框。
    try:
        WebDriverWait(driver, 15).until(
            lambda browser: browser.execute_script(
                "return document.readyState"
            ) == "complete"
        )
    except Exception:
        pass

    if stop_event.is_set():
        raise InterruptedError("收到停止信号")

    save_shortcut = "command" if sys.platform == "darwin" else "ctrl"
    pyautogui.hotkey(save_shortcut, "s")
    time.sleep(1.5)

    # Chrome 的另存为对话框通常会聚焦文件名输入框。
    # 粘贴完整路径，再回车确认保存。
    pyautogui.hotkey(save_shortcut, "a")
    pyperclip.copy(str(save_path))
    pyautogui.hotkey(save_shortcut, "v")
    pyautogui.press("enter")

    # 等待另存为文件写完并稳定。
    deadline = time.monotonic() + timeout
    last_size = None
    stable_since = None

    while time.monotonic() < deadline:
        if stop_event.is_set():
            raise InterruptedError("收到停止信号")

        if save_path.exists() and save_path.is_file():
            current_size = save_path.stat().st_size

            if current_size == last_size:
                if stable_since is not None and time.monotonic() - stable_since >= 1.5:
                    return save_path
            else:
                last_size = current_size
                stable_since = time.monotonic()

        time.sleep(0.5)

    raise TimeoutError(f"另存为后未检测到已完成的文件：{save_path}")


def download_one(driver, target, task_dir, from_list_file):
    """点击目标链接；若直接打开页面，则调用另存为保存页面内容。"""
    if stop_event.is_set():
        raise InterruptedError("程序正在停止")

    if task_dir.exists():
        shutil.rmtree(task_dir, ignore_errors=True)
    task_dir.mkdir(parents=True, exist_ok=True)

    driver.get(page_url_for_target(target, from_list_file))
    WebDriverWait(driver, 30).until(
        EC.presence_of_all_elements_located((By.CSS_SELECTOR, "a[href]"))
    )

    if stop_event.is_set():
        raise InterruptedError("程序正在停止")

    link = locate_page_link(driver, target)
    actual_href = link.get_attribute("href")

    driver.execute_cdp_cmd(
        "Page.setDownloadBehavior",
        {
            "behavior": "allow",
            "downloadPath": str(task_dir),
        },
    )

    link.click()

    result_type, result_file = wait_for_download_or_page(
        driver,
        task_dir,
        DOWNLOAD_TIMEOUT,
    )

    if result_type == "opened_page":
        result_file = save_opened_page_as(
            driver,
            task_dir,
            target,
            actual_href,
            DOWNLOAD_TIMEOUT,
        )

    destination = unique_destination(result_file.name)
    shutil.move(str(result_file), str(destination))

    with done_file_lock:
        with DONE_FILE.open("a", encoding="utf-8") as file:
            file.write(actual_href + "\n")
            file.flush()

    return destination, actual_href


def report_success(target, actual_href, output_file):
    with progress_lock:
        progress["completed"] += 1
        completed = progress["completed"]
        total = progress["total"]
        percent = completed / total * 100 if total else 100

        print(
            f"[{completed}/{total} | {percent:.1f}%] 下载完成：{target}",
            flush=True,
        )
        if target != actual_href:
            print(f"    页面 URL：{actual_href}", flush=True)
        print(
            f"    保存到 {output_file} "
            f"（{output_file.stat().st_size:,} bytes）",
            flush=True,
        )


def report_failure(target, error):
    with progress_lock:
        completed = progress["completed"]
        total = progress["total"]
        percent = completed / total * 100 if total else 0

        print(
            f"[{completed}/{total} | {percent:.1f}%] "
            f"下载失败，将重试：{target}",
            flush=True,
        )
        print(f"    原因：{error}", flush=True)


def worker(worker_id, jobs, cycle_number, from_list_file):
    driver = None
    try:
        driver = create_driver()

        for job_number, target in jobs:
            if stop_event.is_set():
                break

            task_dir = (
                WORK_DIR
                / f"round_{cycle_number:04d}"
                / f"worker_{worker_id:02d}_job_{job_number:05d}"
            )

            try:
                output_file, actual_href = download_one(
                    driver,
                    target,
                    task_dir,
                    from_list_file,
                )
                report_success(target, actual_href, output_file)
            except InterruptedError:
                break
            except Exception as exc:
                if stop_event.is_set():
                    break
                report_failure(target, exc)
    finally:
        if driver is not None:
            close_driver(driver)


def run_download_round(targets, pending_targets, cycle_number, from_list_file):
    already_done = len(targets) - len(pending_targets)

    with progress_lock:
        progress["completed"] = already_done
        progress["total"] = len(targets)

    print(
        f"第 {cycle_number} 轮：总计 {len(targets)} 个，"
        f"已完成 {already_done} 个，待下载 {len(pending_targets)} 个。",
        flush=True,
    )

    if not pending_targets:
        return

    worker_count = min(MAX_WORKERS, len(pending_targets))
    jobs = list(enumerate(pending_targets, start=1))
    worker_jobs = [jobs[index::worker_count] for index in range(worker_count)]

    executor = ThreadPoolExecutor(max_workers=worker_count)
    futures = [
        executor.submit(
            worker,
            worker_id,
            assigned_jobs,
            cycle_number,
            from_list_file,
        )
        for worker_id, assigned_jobs in enumerate(worker_jobs, start=1)
    ]

    try:
        for future in futures:
            try:
                future.result()
            except Exception as exc:
                print(f"工作线程异常，将在下一轮重试：{exc}", flush=True)
        executor.shutdown(wait=True)
    except KeyboardInterrupt:
        stop_event.set()
        executor.shutdown(wait=False, cancel_futures=True)
        raise


def main():
    args = parse_args()
    list_file = Path(args.list_file).expanduser().resolve()

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    try:
        # 列表文件存在时只从列表读取目标，不从页面抽取下载清单。
        from_list_file = list_file.is_file()

        if from_list_file:
            targets = load_download_list(list_file)
            print(
                f"使用下载列表：{list_file}（{len(targets)} 个条目）",
                flush=True,
            )
        else:
            targets = None
            print(
                f"列表文件不存在：{list_file}；将从页面搜索下载链接。",
                flush=True,
            )

        cycle_number = 0

        while not stop_event.is_set():
            cycle_number += 1
            print(f"\n========== 开始第 {cycle_number} 轮 ==========", flush=True)

            if from_list_file:
                current_targets = targets
            else:
                try:
                    current_targets = search_page_for_links()
                except Exception as exc:
                    print(f"搜索页面失败：{exc}", flush=True)
                    stop_event.wait(RETRY_DELAY)
                    continue

            done_urls = load_done_urls()
            pending_targets = [
                target for target in current_targets
                if not target_is_done(target, done_urls)
            ]

            if not pending_targets:
                print(
                    f"全部 {len(current_targets)} 个目标均已下载完成。",
                    flush=True,
                )
                break

            run_download_round(
                current_targets,
                pending_targets,
                cycle_number,
                from_list_file,
            )

            if stop_event.is_set():
                break

            remaining = [
                target for target in current_targets
                if not target_is_done(target, load_done_urls())
            ]

            if remaining:
                print(
                    f"仍有 {len(remaining)} 个目标未完成，"
                    f"{RETRY_DELAY} 秒后重新搜索并重试。",
                    flush=True,
                )
                stop_event.wait(RETRY_DELAY)

    except KeyboardInterrupt:
        print(
            "\n收到 Ctrl+C，正在强制结束脚本启动的 Chrome/ChromeDriver 进程……",
            flush=True,
        )
        stop_event.set()
        close_all_drivers(force=True)
    finally:
        close_all_drivers(force=stop_event.is_set())

    if stop_event.is_set():
        print(
            "程序已停止。已完成目标记录在 downloads/done.txt 中。",
            flush=True,
        )


if __name__ == "__main__":
    main()
