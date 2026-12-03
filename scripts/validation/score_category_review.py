#!/usr/bin/env python3
"""Score a run of the supplements prompt against a reviewer's checked categories (validation_sample_v1).

    python3 src/batch_LLM.py --dataset supplements --videos_dir supplements_validation_videos \
        --results_dir supplements_validation_results_v6
    scripts/validation/score_category_review.py supplements_validation_results_v6 validation_sample_v1_amore.xlsx

The reviewer's sheet (category_check) shows each post's earlier category; the reviewer marked it correct or gave the
right one. Posts the reviewer excluded, or whose category maps to no single current category, aren't scored. Reports
how often the earlier coding ("old") and this run's primary status category ("new") match the reviewer, over all
scored posts and over those held out from the exemplars given to the model designers (Validation_examples_.docx),
then lists the run's mismatches.
"""
import argparse
import glob
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))
from clean_supplements import primary_category  # noqa: E402

# Reviewers' and the earlier coding's wording -> current category names
ALIASES = {
    "branded": "Branded menopause or symptom-targeted formulations",
    "other": "Other, vague, ambiguous or non-classifiable terms", "vague": "Other, vague, ambiguous or non-classifiable terms",
    "herbal": "Herbals, botanicals and phytoestrogenic products", "food": "Foods and dietary items", "dietary": "Foods and dietary items",
    "hormone": "Hormone therapies", "gut": "Gut/microbiome products, including probiotics, prebiotics, postbiotics, symbiotics and fibre",
    "vitamin": "Vitamins and minerals", "fatty": "Fatty acids and oils", "protein": "Protein, amino acids, creatine, body-composition and sports/performance supplements",
    "prescription": "Prescription and over-the-counter medications",
}
# Spreadsheet rows of the posts used as exemplars in Validation_examples_.docx (the updated version)
EXEMPLAR_ROWS = {2, 3, 5, 7, 10, 14, 16, 28, 29, 31, 33, 34, 35, 36, 37, 44, 45, 46, 48, 50, 51, 52, 53, 54, 60, 61,
                 84, 91, 97, 101}


def canon(label):
    if not isinstance(label, str) or "or herbals" in label.lower():   # "branded menopause or herbals" is ambiguous
        return None
    lower = label.lower()
    for key, name in ALIASES.items():
        if lower.startswith(key) or f" {key}" in lower[:12]:
            return name
    return None


def load_run(folder):
    rows = []
    for f in glob.glob(f"{folder}/*.json"):
        result = json.load(open(f))
        result = {k: (str(v) if isinstance(v, (list, dict)) else v) for k, v in result.items()}
        result["video_id"] = os.path.basename(f).rsplit("[", 1)[-1].split("]")[0]
        rows.append(result)
    run = pd.DataFrame(rows).drop_duplicates("video_id")
    run["new"] = run.apply(primary_category, axis=1)
    return run[["video_id", "new"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", help="batch_LLM.py results folder for the validation sample")
    parser.add_argument("review", help="the reviewer's validation_sample_v1 sheet (.xlsx, sheet category_check)")
    args = parser.parse_args()

    c = pd.read_excel(args.review, sheet_name="category_check", dtype={"video_id": str})
    c["row"] = c.index + 2
    correct_col = next(k for k in c.columns if "CATEGORY CORRECT?" in k)
    include_col = next(k for k in c.columns if "INCLUDE?" in k)
    which_col = next(k for k in c.columns if "which category?" in k)
    notes_col = next((k for k in c.columns if k.endswith(": notes")), None)
    correct = c[correct_col].astype(str).str.strip().str.lower()
    include = c[include_col].astype(str).str.strip().str.lower()
    c["truth"] = None
    c.loc[correct == "yes", "truth"] = c.loc[correct == "yes", "LLM_category"].map(canon)
    c.loc[correct == "no", "truth"] = c.loc[correct == "no", which_col].map(canon)
    c["old"] = c.LLM_category.map(lambda v: canon(v) if isinstance(v, str) and not v.startswith("unassigned") else "Unassigned")

    s = c[c.truth.notna() & (include != "no")].merge(load_run(args.results), on="video_id", how="left")
    for name, part in [("all reviewed", s), ("held out (not docx exemplars)", s[~s.row.isin(EXEMPLAR_ROWS)])]:
        print(f"{name}: n={len(part)}  old {(part.old == part.truth).mean():.0%}  new {(part.new == part.truth).mean():.0%}")
    print("\nnew mismatches:")
    for _, r in s[s.new != s.truth].iterrows():
        note = str(r[notes_col])[:50] if notes_col else ""
        print(f"  row {r.row:<3} reviewer={r.truth[:28]:28} new={str(r.new)[:28]:28} | {str(r.supplements_named)[:40]} | {note}")


if __name__ == "__main__":
    main()
