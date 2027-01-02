"""Stops a broken website from going live: missing files, dead links, double ids. python3 tests/check_site.py"""
import pathlib
import re
import sys

D = pathlib.Path(__file__).parent.parent / "docs"
pages = {f.name: f.read_text(encoding="utf-8") for f in D.glob("*.html")}
scripts = "".join(f.read_text(encoding="utf-8") for f in D.glob("*.js"))
bad = [f"{n}.html is missing" for n in ("index", "guide", "support", "privacy", "terms", "legal", "404") if f"{n}.html" not in pages]
for name, s in {**pages, "site.js": (D / "site.js").read_text(encoding="utf-8")}.items():
    ids = re.findall(r'\bid="([^"$]+)"', s) if name.endswith(".html") else []
    bad += [f"{name}: id {i} is used twice" for i in set(ids) if ids.count(i) > 1]
    for h in re.findall(r'(?<![-\w])(?:href|src|poster)="([^"]*)"', s):
        if h.startswith(("http", "mailto:", "/", "data:")) or "$" in h:
            continue
        f, _, part = h.partition("#")
        f = f or name
        if not (D / f).exists():
            bad.append(f"{name}: {h} does not exist")
        elif part and f'id="{part}"' not in pages.get(f, "") + (scripts if f == name else ""):
            bad.append(f"{name}: no section {h}")
for f in re.findall(r"url\(([^)]+)\)", (D / "style.css").read_text()):
    if not (D / f).exists():
        bad.append(f"style.css: {f} does not exist")
video = re.search(r'^\s*video:\s*"([^"]*)"', (D / "config.js").read_text(), re.M)
if video and video[1] and not (D / video[1]).exists():
    bad.append(f"config.js: {video[1]} does not exist")
for f in D.rglob("*"):
    if f.suffix in (".keystore", ".jks", ".aab"):
        bad.append(f"{f.name} must not be on the website")
print("\n".join(bad) or f"{len(pages)} pages checked, no problems")
sys.exit(bool(bad))
