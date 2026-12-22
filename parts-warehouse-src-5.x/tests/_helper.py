# -*- coding: utf-8 -*-
"""测试公共：把项目根加进 sys.path，提供临时数据目录（绝不碰真实 data）。"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class TempData:
    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="tp-test-")
        os.environ["TUANGPARTS_DATA_DIR"] = self.dir
        return self.dir

    def __exit__(self, *exc):
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def item(name, qty, brand="", package="0603", spec="", **kw):
    return dict(name=name, brand=brand, package=package, qty=str(qty), spec=spec, **kw)


def key(name, brand="", package="0603", spec=""):
    return [name, brand, package, spec]
