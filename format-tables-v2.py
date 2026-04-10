import json
import re


def looks_numeric(s):
    cleaned = s.replace(',', '').replace('$', '').strip()
    if cleaned.startswith('(') and cleaned.endswith(')'):
        cleaned = '-' + cleaned[1:-1]
    if cleaned == '—':
        return True
    return bool(re.match(r'^-?[\d.]+$', cleaned))


def parse_num(s):
    cleaned = s.replace(',', '').replace('$', '').strip()
    if cleaned.startswith('(') and cleaned.endswith(')'):
        cleaned = '-' + cleaned[1:-1]
    if cleaned == '—':
        return 0
    try:
        return float(cleaned) if '.' in cleaned else int(cleaned)
    except ValueError:
        return s


def tokenize(line):
    raw = [s.strip() for s in re.split(r'\s{2,}|\t', line.strip()) if s.strip()]
    merged = []
    i = 0
    while i < len(raw):
        token = raw[i]
        if token in ('$', '($') and i + 1 < len(raw) and looks_numeric(raw[i + 1]):
            merged.append(token + raw[i + 1])
            i += 2
        elif re.match(r'^\$\s+', token):
            merged.append(re.sub(r'\$\s+', '$', token))
            i += 1
        else:
            merged.append(token)
            i += 1
    return merged


def extract_table_title(lines):
    title_lines = []
    for i, line in enumerate(lines):
        tokens = tokenize(line)
        if not tokens:
            continue
        num_count = sum(1 for t in tokens if looks_numeric(t))
        has_dates = bool(re.search(
            r'\d{1,2}/\d{1,2}/\d{4}|\b(January|February|March|April|May|June|July|August|September|October|November|December)\b',
            line, re.I
        ))
        if num_count < len(tokens) * 0.3 and not has_dates:
            title_lines.append(line.strip())
        else:
            return ' '.join(title_lines).strip(), lines[i:]
    return ' '.join(title_lines).strip(), []


def table_to_json(raw_text, style='records', key_col='auto'):
    """
    Convert raw extracted table text to JSON, capturing prose title if present.

    Parameters
    ----------
    raw_text : str
        Raw text from PDF/OCR/litepharce extraction.
    style : str
        'records'  -> list of dicts, one per row
        'keyed'    -> dict keyed by the row-name column
        'columns'  -> dict of column-name -> list of values
    key_col : int or 'auto'
        Which column index is the row label. 'auto' = detect automatically.

    Returns
    -------
    dict with keys:
        'title'   -> prose header describing the table (empty string if none)
        'headers' -> list of column headers detected
        'data'    -> parsed table in the requested style
    """
    lines = [l for l in raw_text.strip().split('\n') if l.strip()]

    # ── 1. Extract prose title ────────────────────────────────────────────────
    title, table_lines = extract_table_title(lines)

    if len(table_lines) < 2:
        raise ValueError("Not enough table lines found after title.")

    # ── 2. Find header line ───────────────────────────────────────────────────
    header_idx = 0
    header_tokens = []
    for i, line in enumerate(table_lines[:4]):
        tokens = tokenize(line)
        num_count = sum(1 for t in tokens if looks_numeric(t))
        has_dates = bool(re.search(
            r'\d{1,2}/\d{1,2}/\d{4}|\b(January|February|March|April|May|June|July|August|September|October|November|December)\b|\b\d{4}\b',
            line, re.I
        ))
        if (num_count < len(tokens) * 0.4 and has_dates) or (i == 0 and not has_dates):
            header_idx = i
            header_tokens = tokens
            if has_dates:
                break

    # Check if next line is a sub-header (e.g. year on second line)
    next_line_idx = header_idx + 1
    if next_line_idx < len(table_lines):
        next_tokens = tokenize(table_lines[next_line_idx])
        num_in_next = sum(1 for t in next_tokens if looks_numeric(t))
        has_dates_next = bool(re.search(
            r'\d{1,2}/\d{1,2}/\d{4}|\b\d{4}\b', table_lines[next_line_idx]
        ))
        if has_dates_next or (len(next_tokens) > len(header_tokens) and num_in_next < len(next_tokens) * 0.6):
            if len(next_tokens) == len(header_tokens):
                headers = [f"{h} {n}".strip() for h, n in zip(header_tokens, next_tokens)]
            else:
                headers = next_tokens
            data_start = next_line_idx + 1
        else:
            headers = header_tokens
            data_start = header_idx + 1
    else:
        headers = header_tokens
        data_start = header_idx + 1

    # ── 3. Skip unit/annotation lines like "(In millions)" ───────────────────
    while data_start < len(table_lines):
        t = tokenize(table_lines[data_start])
        if t and re.match(r'^\(in\b', ' '.join(t), re.I):
            data_start += 1
        else:
            break

    data_rows = [tokenize(line) for line in table_lines[data_start:] if tokenize(line)]

    # ── 4. Pad headers if needed ──────────────────────────────────────────────
    max_cols = max((len(r) for r in data_rows), default=len(headers))
    if len(headers) < max_cols:
        headers = ['name'] + headers

    # ── 5. Auto-detect key column ─────────────────────────────────────────────
    if key_col == 'auto':
        key_col = 0
        for c in range(min(3, max_cols)):
            vals = [row[c] for row in data_rows if c < len(row)]
            if sum(1 for v in vals if not looks_numeric(v)) >= len(vals) * 0.5:
                key_col = c
                break

    # ── 6. Build output ───────────────────────────────────────────────────────
    if style == 'records':
        data = []
        for row in data_rows:
            obj = {}
            for i, h in enumerate(headers):
                if i >= len(row):
                    continue
                v = row[i]
                obj[h] = parse_num(v) if i != key_col and looks_numeric(v) else v
            data.append(obj)

    elif style == 'keyed':
        data = {}
        for row in data_rows:
            key = row[key_col] if key_col < len(row) else f'row_{len(data)}'
            obj = {}
            for i, h in enumerate(headers):
                if i == key_col or i >= len(row):
                    continue
                v = row[i]
                obj[h] = parse_num(v) if looks_numeric(v) else v
            data[key] = obj

    elif style == 'columns':
        data = {h: [] for h in headers}
        for row in data_rows:
            for i, h in enumerate(headers):
                if i >= len(row):
                    data[h].append(None)
                    continue
                v = row[i]
                data[h].append(parse_num(v) if i != key_col and looks_numeric(v) else v)

    else:
        raise ValueError(f"Unknown style '{style}'. Use 'records', 'keyed', or 'columns'.")

    return {
        "title": title,
        "headers": headers,
        "data": data
    }


# ── Input ─────────────────────────────────────────────────────────────────────

raw = """
—@— Advanced Micro Devices, Inc.  S&P 500 Index    —— S&P 500 Semiconductors Index

                                Base Period                           Years Ended
    Company / Index              12/31/2016  12/30/2017    12/29/2018  12/28/2019      12/26/2020  12/25/2021
    Advanced Micro Devices, Inc.    100                91   157        407                810           1,289
    S&P 500 Index                   100               122   115        154                179             231
    S&P 500 Semiconductors Index    100               136   127        188                264             403
"""

if __name__ == '__main__':
    result = table_to_json(raw, style='keyed')
    print(json.dumps(result, indent=2))