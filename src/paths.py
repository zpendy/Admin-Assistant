# -*- coding: utf-8 -*-
"""路径解析：区分数据目录（持久化）与资源目录（打包临时）"""
import os
import sys

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    DATA_BASE = os.path.dirname(os.path.abspath(sys.executable))   # exe 所在目录，持久
    RES_BASE = getattr(sys, "_MEIPASS", DATA_BASE)                  # 资源临时目录
else:
    DATA_BASE = os.path.dirname(os.path.abspath(__file__))
    RES_BASE = DATA_BASE


def data_path(*parts):
    return os.path.join(DATA_BASE, *parts)


def res_path(*parts):
    return os.path.join(RES_BASE, *parts)
