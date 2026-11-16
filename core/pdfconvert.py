# -*- coding: utf-8 -*-
"""PDF を自動で表に変換する（スプレッドシート／Excel 化）。

PDFを渡すと、中身を見て取り出し方（ロジック）を自動で組み立て、1つ以上の表(DataFrame)にする。

あらゆるレイアウトに対応するため、ページごとに複数手法を信頼順に試し、最初に「本物の表」が
取れた手法を採用する（camelot/OCRは重いので pdfplumber 系で取れないときだけ実行）。

手法の順序:
  0. 開く前にページ構造を正規化（PyMuPDF(fitz)→pypdf の順。古い/壊れたPDFを開けるように）
  1. JPXの相場表PDF（stq日報など）→ 専用パーサ pdfparse
  2. 罫線表 … pdfplumber の extract_tables（罫線ベース）
  3. camelot lattice … 罫線・結合セルに強い
  4. 文字位置表 … pdfplumber の text ストラテジ（罫線が無く余白で揃う表）
  5. camelot stream … 余白区切りの表
  6. 座標復元 … 単語のX座標をクラスタリングして列を復元
  7. OCR … 文字情報が無いスキャン画像PDF（PaddleOCR＝日本語高精度→tesseract の順）
  8. どれも表にならなければ本文テキストを1列で（pdfplumber→pypdfの順。最低限情報は残す）

PyMuPDF/camelot/pdf2image/PaddleOCR/pytesseract が未導入でも本体は動く（その手法だけ自動スキップ）。

返り値: (sheets, log)
  sheets : {シート名: DataFrame}  … そのまま exporter.export で xlsx/csv に書ける
  log    : 組み立て過程の説明（どの方式で何表取れたか）
"""

import io
import re

import pandas as pd

from .utils import safe_sheet_name


def _dedup_columns(cols):
    seen, out = {}, []
    for i, c in enumerate(cols):
        name = str(c).strip() if c is not None and str(c).strip() else f"列{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        out.append(name)
    return out


def _table_to_df(tbl):
    """pdfplumber の表（行×セルの2次元リスト）を DataFrame にする。
    1行目が見出しらしければ見出しに使う。空行・空列は落とす。"""
    rows = [[("" if c is None else str(c).strip()) for c in r] for r in (tbl or [])]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return None
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    header, body = rows[0], rows[1:]
    header_like = body and sum(bool(c) for c in header) >= width / 2 and \
        not all(re.fullmatch(r"[-+]?[0-9,.\s]*", c or "") for c in header)
    if header_like and body:
        df = pd.DataFrame(body, columns=_dedup_columns(header))
    else:
        df = pd.DataFrame(rows, columns=[f"列{i + 1}" for i in range(width)])
    df = df.loc[:, [any(str(v).strip() for v in df[c]) for c in df.columns]]   # 空列を除去
    return df if not df.empty else None


def _words_to_df(words, x_tol=12.0):
    """座標付き単語から表を復元する（罫線が無いPDF向けの簡易版）。
    Y でまとめて行、X の代表位置でクラスタリングして列にする。"""
    if not words:
        return None
    # 行：top が近いものをまとめる
    lines = {}
    for w in words:
        key = round(float(w["top"]) / 3.0)
        lines.setdefault(key, []).append(w)
    # 列の基準X：全単語の x0 を集めて近いものを束ねる
    xs = sorted(float(w["x0"]) for w in words)
    cols = []
    for x in xs:
        if not cols or x - cols[-1] > x_tol:
            cols.append(x)
    if len(cols) < 2:
        return None

    def col_of(x):
        best, bi = 1e9, 0
        for i, cx in enumerate(cols):
            if abs(x - cx) < best:
                best, bi = abs(x - cx), i
        return bi

    rows = []
    for key in sorted(lines):
        cells = [""] * len(cols)
        for w in sorted(lines[key], key=lambda w: float(w["x0"])):
            i = col_of(float(w["x0"]))
            cells[i] = (cells[i] + " " + w["text"]).strip() if cells[i] else w["text"]
        if any(cells):
            rows.append(cells)
    # 列ごとの充足率で、散発的な列（＝文章がたまたま散った列）を落とす
    nrow = len(rows)
    if nrow < 3:
        return None                      # 2行以下は表と見なさない（本文の誤分割を防ぐ）
    keep = [i for i in range(len(cols))
            if sum(1 for r in rows if r[i].strip()) >= max(2, nrow * 0.4)]
    if len(keep) < 2:
        return None
    rows = [[r[i] for i in keep] for r in rows]
    rows = [r for r in rows if any(c.strip() for c in r)]
    filled = sum(1 for r in rows for c in r if c.strip())
    if nrow == 0 or filled / (len(rows) * len(keep)) < 0.5:   # 全体の充足率が低い＝表ではない
        return None
    df = pd.DataFrame(rows, columns=[f"列{i + 1}" for i in range(len(keep))])
    return df if not df.empty else None


def _looks_like_jpx_quote(text, filename):
    """JPXの相場表PDF（stq日報など）かどうかの判定。"""
    name = (filename or "").lower()
    if re.search(r"stq|sihan|_quote|quotation", name):
        return True
    head = text[:4000]
    # 「コード 単位+銘柄名 … VWAP …」の2行形式は英語社名行が混じる
    return bool(re.search(r"\n\s*\d{3}[0-9A-Z]\s+\d", head)) and "VWAP" in text


def write_sheets_xlsx(sheets, path):
    """{シート名: DataFrame} を1つの xlsx に書き出す。シート名は31文字・重複回避。"""
    import pandas as pd
    used = set()
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        for name, df in sheets.items():
            sn = safe_sheet_name(name)[:31] or "Sheet"
            base, i = sn, 1
            while sn in used:
                i += 1
                sn = f"{base[:28]}_{i}"
            used.add(sn)
            df.to_excel(w, sheet_name=sn, index=False)
    return path


def convert_pdf_file(pdf_path, out_path=None):
    """PDFファイルを読み、同じ場所（または out_path）に xlsx を作って返す。
    表が1つも取れなければ None を返す（本文テキストだけの場合も xlsx 化はする）。"""
    import os
    raw = open(pdf_path, "rb").read()
    sheets, log = convert_pdf_bytes(raw, os.path.basename(pdf_path))
    if not sheets:
        return None, log
    if out_path is None:
        out_path = os.path.splitext(pdf_path)[0] + ".xlsx"
    write_sheets_xlsx(sheets, out_path)
    return out_path, log


def _score_df(df):
    """表としての「中身の濃さ」を点数化する。列数の多い・空セルの少ない表を高く評価。"""
    if df is None or getattr(df, "empty", True):
        return 0.0
    nr, nc = df.shape
    if nr < 1 or nc < 1:
        return 0.0
    filled = int((df.astype(str).apply(lambda s: s.str.strip() != "")).values.sum())
    if nc < 2:
        return filled * 0.2            # 1列（本文テキスト）は表としては低評価
    return filled + nc * 2.0           # 列が立っているほど加点


def _pdfplumber_text_tables(page):
    """罫線が無く文字位置だけで並ぶ表を、pdfplumber の text ストラテジで抽出する。"""
    out = []
    try:
        ts = {"vertical_strategy": "text", "horizontal_strategy": "text",
              "snap_tolerance": 4, "join_tolerance": 4}
        for tbl in (page.extract_tables(ts) or []):
            df = _table_to_df(tbl)
            if df is not None:
                out.append(df)
    except Exception:
        pass
    return out


def _camelot_tables(raw):
    """camelot で表を抽出し {flavor: {ページ番号: [DataFrame,…]}} を返す。
    flavor は lattice（罫線）と stream（余白区切り）。使えなければ空を返す。"""
    import os
    import tempfile
    result = {"lattice": {}, "stream": {}}
    try:
        import camelot
    except Exception:
        return result
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(raw)
            tmp = f.name
        for flavor in ("lattice", "stream"):
            try:
                tables = camelot.read_pdf(tmp, pages="all", flavor=flavor,
                                          suppress_stdout=True)
            except Exception:
                continue
            for t in tables:
                df = _table_to_df(t.df.values.tolist())
                if df is None:
                    continue
                pg = int(getattr(t, "page", 1) or 1)
                result[flavor].setdefault(pg, []).append(df)
    except Exception:
        pass
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except Exception:
                pass
    return result


def _is_tableish(df):
    """「本物の表」とみなせるか（2列×2行以上・ある程度セルが埋まっている）。"""
    if df is None or getattr(df, "empty", True):
        return False
    nr, nc = df.shape
    if nr < 2 or nc < 2:
        return False
    filled = int((df.astype(str).apply(lambda s: s.str.strip() != "")).values.sum())
    return filled >= 4


_PADDLE = {}


def _paddle_words(img):
    """PaddleOCR（任意依存・日本語高精度）で単語＋座標を返す。使えなければ None。"""
    try:
        import numpy as np
        from paddleocr import PaddleOCR
    except Exception:
        return None
    try:
        if "ocr" not in _PADDLE:
            _PADDLE["ocr"] = PaddleOCR(use_angle_cls=True, lang="japan", show_log=False)
        res = _PADDLE["ocr"].ocr(np.array(img), cls=True)
        words = []
        for line in (res[0] if res else []) or []:
            box, (text, conf) = line[0], line[1]
            if float(conf) >= 0.3 and str(text).strip():
                words.append({"x0": float(min(p[0] for p in box)),
                              "top": float(min(p[1] for p in box)), "text": str(text)})
        return words
    except Exception:
        return None


def _ocr_page_df(raw, pi):
    """文字情報を持たない（スキャン画像）ページをOCRして表／本文にする。
    PaddleOCR（日本語高精度・任意）→ tesseract の順。単語座標でクラスタリングして列を復元。"""
    try:
        from pdf2image import convert_from_bytes
    except Exception:
        return None, None, "画像化ライブラリ(pdf2image)無し"
    try:
        imgs = convert_from_bytes(raw, dpi=200, first_page=pi, last_page=pi)
        if not imgs:
            return None, None, "OCR用に画像化できない"
        img = imgs[0]

        # (1) PaddleOCR（あれば最優先・日本語に強い）
        pw = _paddle_words(img)
        if pw:
            df = _words_to_df(pw)
            if df is not None and len(df.columns) >= 2:
                return df, "OCR(Paddle・座標復元)", "japan"
            texts = [w["text"] for w in pw]
            if texts:
                return pd.DataFrame({"本文(OCR)": texts}), "OCR(Paddle・本文)", "japan"

        # (2) tesseract（jpn辞書があれば日本語も）
        try:
            import pytesseract
        except Exception:
            return None, None, "OCRエンジン無し（paddleocr か pytesseract を導入）"
        lang = "jpn+eng" if _tess_has_jpn() else "eng"
        data = pytesseract.image_to_data(img, lang=lang,
                                          output_type=pytesseract.Output.DICT)
        words = [{"x0": float(data["left"][i]), "top": float(data["top"][i]),
                  "text": data["text"][i]}
                 for i in range(len(data["text"]))
                 if data["text"][i].strip() and str(data["conf"][i]) not in ("-1", "")
                 and float(data["conf"][i]) >= 30]
        df = _words_to_df(words)
        if df is not None and len(df.columns) >= 2:
            return df, "OCR(座標復元)", lang
        txt = pytesseract.image_to_string(img, lang=lang)
        lines = [ln for ln in txt.splitlines() if ln.strip()]
        if lines:
            return pd.DataFrame({"本文(OCR)": lines}), "OCR(本文)", lang
    except Exception as e:
        return None, None, f"OCR失敗（{str(e)[:40]}）"
    return None, None, "OCRで何も読めない"


def _tess_has_jpn():
    try:
        import subprocess
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                             text=True, timeout=10).stdout
        return "jpn" in out.split()
    except Exception:
        return False


def _reopen_ok(data):
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return len(pdf.pages) > 0
    except Exception:
        return False


def _normalize_pdf(raw):
    """pdfplumber が開けない（0ページ・例外）古い/壊れたPDFを書き直して開けるようにする。
    PyMuPDF(fitz)→pypdf の順で試す（fitzの方が壊れたPDFに強く高速）。
    返り値 (bytes, 書き直したか)。どちらも駄目なら元のbytesを返す。"""
    if _reopen_ok(raw):
        return raw, False
    # (1) PyMuPDF（任意依存・壊れたPDFに強い）で開いて書き直す
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=raw, filetype="pdf")
        if doc.page_count > 0:
            data = doc.tobytes()
            doc.close()
            if _reopen_ok(data):
                return data, True
    except Exception:
        pass
    # (2) pypdf で書き直す（純Python・外部依存なし）
    try:
        from pypdf import PdfReader, PdfWriter
        w = PdfWriter()
        for p in PdfReader(io.BytesIO(raw)).pages:
            w.add_page(p)
        buf = io.BytesIO()
        w.write(buf)
        data = buf.getvalue()
        if _reopen_ok(data):
            return data, True
    except Exception:
        pass
    return raw, False


def convert_pdf_bytes(raw, filename=""):
    """PDFのバイト列を {シート名: DataFrame} に変換する。log も返す。"""
    import pdfplumber

    log = []
    sheets = {}

    raw, fixed = _normalize_pdf(raw)          # 古い/壊れたページ構造を pypdf で正規化
    if fixed:
        log.append("ページ構造を修復して解析（pypdfで書き直し）")

    # 全文テキスト（判定・フォールバック用）
    full_text = ""
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            npages = len(pdf.pages)
            full_text = "\n".join((p.extract_text() or "") for p in pdf.pages[:3])
    except Exception as e:
        return {}, [f"PDFを開けませんでした: {e}"]
    log.append(f"ページ数 {npages}")

    # ① JPX相場表PDF → 専用パーサ
    if _looks_like_jpx_quote(full_text, filename):
        try:
            from .pdfparse import parse_quotes
            df = parse_quotes(raw)
            if df is not None and not df.empty:
                sheets["JPX相場表"] = df
                log.append(f"JPX相場表パーサで {len(df)} 行を抽出（コード・四本値・VWAP等）")
                return sheets, log
        except Exception as e:
            log.append(f"JPX専用パーサは不発（{str(e)[:50]}）。汎用解析に切り替え")

    # ②③ ページごとに複数手法で抽出し、最も中身の濃い結果を採る（あらゆるレイアウトに対応）
    #   罫線 / 文字位置 / camelot(lattice・stream) / 座標復元 / OCR を試し、スコアで選ぶ
    # camelot は重い（cv2/罫線解析）ので、pdfplumber系で取れないページがあったとき初めて実行する
    _cam = {}

    def get_cam():
        if not _cam:
            _cam.update(_camelot_tables(raw))
        return _cam

    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        n_tbl, used = 0, set()
        for pi, page in enumerate(pdf.pages, 1):
            # 信頼できる順に手法を並べ、「本物の表」が最初に取れた手法を採用する
            #（最大セル数で選ぶと余白ストラテジのノイズ表に負けるため、順番＋表らしさで判定）
            producers = [
                ("罫線表", lambda: [_table_to_df(t) for t in (page.extract_tables() or [])]),
                ("camelot罫線", lambda: get_cam().get("lattice", {}).get(pi, [])),
                ("文字位置表", lambda: _pdfplumber_text_tables(page)),
                ("camelot余白", lambda: get_cam().get("stream", {}).get(pi, [])),
                ("座標復元", lambda: [_words_to_df(page.extract_words(use_text_flow=False))]),
            ]
            adopted = None
            for name, prod in producers:
                try:
                    dfs = prod() or []
                except Exception:
                    dfs = []
                good = [d for d in dfs if _is_tableish(d)]
                if good:
                    adopted = (name, good)
                    break

            # どれも表にならず、かつ文字情報が無い（＝スキャン画像）ならOCR
            if adopted is None:
                has_text = False
                try:
                    has_text = bool(page.chars)
                except Exception:
                    pass
                if not has_text:
                    odf, how, lang = _ocr_page_df(raw, pi)
                    if odf is not None:
                        adopted = (how, [odf])
                        used.add(f"OCR[{lang}]" if lang else "OCR")

            if adopted is None:
                continue
            name, good = adopted
            for ti, d in enumerate(good, 1):
                key = f"p{pi}" + (f"_t{ti}" if len(good) > 1 else "")
                sheets[safe_sheet_name(key)] = d
                n_tbl += 1
            if not name.startswith("OCR"):
                used.add(name)
        if n_tbl:
            log.append(f"汎用表抽出：{n_tbl} 表（採用手法：{'／'.join(sorted(used)) or '座標復元'}）")

    # ④ それでも空なら全文テキストを1列で（pdfplumber→だめならpypdfの順で最後まで粘る）
    if not sheets:
        lines = []
        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                for page in pdf.pages:
                    lines += [ln for ln in (page.extract_text() or "").splitlines() if ln.strip()]
        except Exception:
            pass
        if not lines:                            # pdfplumberが0ページ等でも pypdf で粘る
            try:
                from pypdf import PdfReader
                for page in PdfReader(io.BytesIO(raw)).pages:
                    lines += [ln for ln in (page.extract_text() or "").splitlines() if ln.strip()]
                if lines:
                    log.append("pdfplumberで解析できず、pypdfで本文テキストを抽出")
            except Exception:
                pass
        if lines:
            sheets["本文"] = pd.DataFrame({"本文": lines})
            log.append(f"表が見つからないため本文テキスト {len(lines)} 行を書き出し")
        else:
            log.append("テキストも表も取り出せませんでした"
                       "（スキャン画像のみのPDF。文字情報が無いためOCRが必要）")

    return sheets, log
