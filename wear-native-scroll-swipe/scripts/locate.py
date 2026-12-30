#!/usr/bin/env python3
"""Read-only shortlist of Wear UI integration points in baksmali/apktool folders."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re

RULES = {
    "Host / content": r"->setContentView\(|Landroidx/compose/ui/platform/ComposeView;-><init>",
    "Wear lists": r"TransformingLazyColumn|ScalingLazyColumn|wear-compose:tlc:measure",
    "Indicator state": r"ScrollIndicatorState|PositionIndicatorState|positionFraction|sizeFraction",
    "Swipe / navigation": r"SwipeDismissableNavHost|SwipeToDismissScene|SwipeToDismissBox|SwipeDismissLayout|FEATURE_SWIPE_TO_DISMISS",
    "View scrollbars": r"->setVerticalScrollBarEnabled\(|\.method [^\n]*computeVerticalScroll(?:Extent|Range|Offset)\(",
    "Window flags": r"->request(?:Window)?Feature\(I\)Z",
}
PATTERNS = {k: re.compile(v) for k, v in RULES.items()}
METHOD = re.compile(r"^\.method [^\n]+", re.M)
CALL = re.compile(r"invoke-static(?:/range)? [^\n]*?, (L[^;]+;->[^(\s]+\([^)\n]*\)V)")


def inspect(path, results, hierarchy):
    text = path.read_text(encoding="utf-8")
    if hierarchy is not None:
        cls = re.search(r"^\.class [^\n]*?(L[^\s;]+;)", text, re.M)
        parent = re.search(r"^\.super (L[^\s;]+;)", text, re.M)
        if cls:
            hierarchy[cls[1]] = (path, parent[1] if parent else None)
    if not any(p.search(text) for p in PATTERNS.values()) and "->floatValue()F" not in text:
        return
    for m in METHOD.finditer(text):
        end = text.find(".end method", m.end())
        if end < 0:
            continue
        body = text[m.start():end]
        hits = {}
        for label, pattern in PATTERNS.items():
            match = pattern.search(body)
            if match:
                hits[label] = (match.start(), match[0])
        # Wear Material often inlines DrawScope into a lambda that draws the
        # track before and after the thumb with the same float-heavy helper.
        if body.count("->floatValue()F") >= 2 and ("sub-float" in body or "mul-float" in body):
            calls = Counter(CALL.findall(body))
            for signature, count in calls.most_common():
                params = signature.split("(", 1)[1].split(")", 1)[0]
                if count >= 2 and re.sub("L[^;]+;", "", params).count("F") >= 3:
                    hits["Possible segmented indicator"] = (body.find(signature), f"{count} calls to {signature}")
                    break
        for label, (offset, reason) in hits.items():
            line = text.count("\n", 0, m.start() + offset) + 1
            results[label].append(f"{path}:{line}  {m[0].split()[-1]}  [{reason}]")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dirs", type=Path, nargs="+")
    parser.add_argument("--activity", help="Fully qualified Activity name, follow its superclasses")
    parser.add_argument("--limit", type=int, default=12, help="Max hits per category")
    args = parser.parse_args()
    results = defaultdict(list)
    hierarchy = {} if args.activity else None
    n = 0
    for root in args.dirs:
        if not root.is_dir():
            parser.error(f"Not a directory: {root}")
        for path in sorted(root.rglob("*.smali")):
            inspect(path, results, hierarchy)
            n += 1
    if not n:
        parser.error("No smali files found")
    print(f"{n} smali files. Candidates only; confirm call sites and state semantics.")
    if args.activity:
        descriptor = "L" + args.activity.replace(".", "/") + ";"
        print("\nActivity hierarchy")
        while descriptor in hierarchy:
            path, descriptor = hierarchy.pop(descriptor)
            print(path)
            lines = path.read_text(encoding="utf-8").splitlines()
            for number, line in enumerate(lines, 1):
                if line.startswith(".method ") and " onCreate(Landroid/os/Bundle;" in line:
                    print(f"  {number}  {line}")
        if descriptor:
            print("Outside these folders:", descriptor)
    for label, matches in sorted(results.items()):
        print(f"\n{label} ({len(matches)})")
        print(*matches[:args.limit], sep="\n")


if __name__ == "__main__":
    main()
