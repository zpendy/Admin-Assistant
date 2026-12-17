# -*- coding: utf-8 -*-
"""Windows 窗口管理：查找、显示、隐藏、置前"""
import os
import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32

SW_HIDE = 0
SW_SHOW = 5
SW_RESTORE = 9

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def process_name(hwnd):
    """返回窗口所属进程的可执行文件名（小写）"""
    try:
        from ctypes import wintypes
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        ctypes.windll.kernel32.CloseHandle(h)
        return os.path.basename(buf.value).lower()
    except Exception:
        return ""


def minimize(hwnd):
    """最小化窗口（SW_MINIMIZE=6）"""
    user32.ShowWindow(hwnd, 6)


def find_windows(title_contains, include_hidden=True, class_filter=None, process_filter=None):
    """按标题+可选类名+可选进程名查找窗口句柄。
    class_filter/process_filter 用于排除同名文件夹的资源管理器窗口等误匹配。"""
    found = []

    def cb(hwnd, lparam):
        if include_hidden or user32.IsWindowVisible(hwnd):
            if title_contains in _window_title(hwnd):
                if class_filter and class_name(hwnd) not in class_filter:
                    return True
                if process_filter and process_name(hwnd) not in process_filter:
                    return True
                found.append(hwnd)
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


def is_visible(hwnd):
    return bool(user32.IsWindowVisible(hwnd))


def is_iconic(hwnd):
    """是否处于最小化状态"""
    return bool(user32.IsIconic(hwnd))


def show(hwnd):
    user32.ShowWindow(hwnd, SW_SHOW)
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)


def hide(hwnd):
    user32.ShowWindow(hwnd, SW_HIDE)
