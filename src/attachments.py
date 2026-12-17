# -*- coding: utf-8 -*-
"""行政助手 - 费用记录附件的本地文件存取（v1.33）

文件统一放在 data/attachments/<记录ID>/ 下，磁盘文件名由服务端生成
（uuid + 原扩展名），原始文件名只保存在数据库里，用于显示与下载。
"""
import os
import shutil
import uuid
import zipfile

import paths

ATT_DIR = paths.data_path("data", "attachments")
MAX_FILE_SIZE = 20 * 1024 * 1024      # 单文件 20MB


def record_dir(record_id):
    return os.path.join(ATT_DIR, str(int(record_id)))


def clean_filename(name):
    """去掉路径与控制字符，避免路径穿越；保留中文与常见符号。"""
    name = str(name or "").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ord(ch) >= 32 and ch not in '<>:"/\\|?*')
    name = name.strip(" .")
    return name[:180] or "附件"


def _ext(name):
    ext = os.path.splitext(name)[1]
    return "".join(ch for ch in ext if ch.isalnum() or ch in "._+-")[:12]


def store(record_id, filename, content):
    """写入一个附件文件，返回 (磁盘文件名, 字节数)。"""
    d = record_dir(record_id)
    os.makedirs(d, exist_ok=True)
    stored = uuid.uuid4().hex + _ext(filename)
    path = os.path.join(d, stored)
    with open(path, "wb") as f:
        f.write(content)
    return stored, len(content)


def path_of(record_id, stored):
    """由记录 ID + 磁盘文件名还原路径；拒绝任何路径穿越。"""
    if not stored or "/" in stored or "\\" in stored or ".." in stored:
        return None
    p = os.path.join(record_dir(record_id), stored)
    return p if os.path.isfile(p) else None


def remove_file(record_id, stored):
    p = path_of(record_id, stored)
    if p:
        try:
            os.remove(p)
        except OSError:
            pass


def remove_record_dir(record_id):
    d = record_dir(record_id)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)


def clear_all():
    if os.path.isdir(ATT_DIR):
        shutil.rmtree(ATT_DIR, ignore_errors=True)
    os.makedirs(ATT_DIR, exist_ok=True)


def zip_all(dest):
    """把整个附件目录打包成 zip；无附件时不生成文件并返回 False。"""
    if not os.path.isdir(ATT_DIR) or not any(
            files for _, _, files in os.walk(ATT_DIR)):
        return False
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(ATT_DIR):
            for name in files:
                fp = os.path.join(root, name)
                z.write(fp, os.path.relpath(fp, ATT_DIR))
    return True


def unzip_all(src):
    """从 zip 恢复附件目录（先清空，避免残留孤儿文件）。"""
    clear_all()
    with zipfile.ZipFile(src, "r") as z:
        for info in z.infolist():
            rel = info.filename.replace("\\", "/")
            if rel.startswith("/") or ".." in rel.split("/"):
                continue
            dest = os.path.join(ATT_DIR, *rel.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as fsrc, open(dest, "wb") as fdst:
                shutil.copyfileobj(fsrc, fdst)
