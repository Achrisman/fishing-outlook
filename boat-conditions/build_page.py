"""Inject latest.json into page.html -> out/index.html (the published page).

Usage: python3 build_page.py [--data latest.json] [--out out/index.html]
"""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARK = "/*__DATA__*/null"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(HERE / "latest.json"))
    ap.add_argument("--out", default=str(HERE / "out" / "index.html"))
    a = ap.parse_args()

    tpl = (HERE / "page.html").read_text(encoding="utf-8")
    if tpl.count(MARK) != 1:
        raise SystemExit("page.html must contain the data marker exactly once")
    data = json.loads(Path(a.data).read_text(encoding="utf-8"))
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(tpl.replace(MARK, blob), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
