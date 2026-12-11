# -*- coding: utf-8 -*-
"""抽出ロイド君1号の本体。"""
import warnings

# 配布Excelの「印刷範囲」の定義が壊れているときに openpyxl が毎回警告を出し、
# PowerShell が「UserWarning: Print area cannot be set …」で埋まる（2026-12-12 の実行）。
# 中身の読み取りには関係しないので出さない。
warnings.filterwarnings("ignore", message=r"Print area cannot be set", module=r"openpyxl")
warnings.filterwarnings("ignore", message=r"Workbook contains no default style", module=r"openpyxl")
warnings.filterwarnings("ignore", message=r"Data Validation extension is not supported", module=r"openpyxl")
