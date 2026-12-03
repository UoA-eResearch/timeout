#!/usr/bin/env python3
"""Score a returned blind A/B review sheet (from build_ab_review.py) against its key.

    scripts/validation/score_ab_review.py ab_review_v1_Amore.xlsx ../ab_work/ab_review_v1_key.csv --exclude 12 87

For the category and the target group, counts how often the reviewer preferred the new (prompt) coding, the old
(keyword-rule) coding, found both fine or neither, and reports how often each method was acceptable (preferred or
"both fine") among the posts compared. --exclude drops posts, e.g. ones the reviewer found weren't about menopause.
"""
import argparse

import pandas as pd

COMPARED = ["new", "old", "both fine", "neither"]


def outcome(choice, a_is):
    c = str(choice).strip().lower()
    if c in ("a", "b"):
        return a_is if c == "a" else ("new" if a_is == "old" else "old")
    if c.startswith("both"):
        return "both fine"
    return {"neither": "neither", "same": "same"}.get(c, "unsure/blank")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("review", help="the returned review sheet (.xlsx, sheet ab_review)")
    parser.add_argument("key", help="the key CSV written by build_ab_review.py")
    parser.add_argument("--exclude", type=int, nargs="*", default=[], help="post numbers to leave out")
    args = parser.parse_args()

    review = pd.read_excel(args.review, sheet_name="ab_review")
    d = review.merge(pd.read_csv(args.key), on="post")
    d = d[~d.post.isin(args.exclude)]
    for dim, choice_prefix, a_col, opt_a, opt_b in [
            ("Category", "REVIEW: better category", "category_A", "Category option A", "Category option B"),
            ("Target", "REVIEW: better target", "target_A", "Target option A", "Target option B")]:
        choice = next(c for c in d.columns if c.startswith(choice_prefix))
        result = pd.Series([outcome(c, a) for c, a in zip(d[choice], d[a_col])], index=d.index)
        compared = result[result.isin(COMPARED)]
        print(f"\n{dim} ({len(compared)} compared; excluded posts {sorted(args.exclude)}):")
        counts = result.value_counts()
        for k in COMPARED + ["same", "unsure/blank"]:
            print(f"  {k:12} {counts.get(k, 0):4}")
        print(f"  acceptable: new {compared.isin(['new', 'both fine']).mean():.0%}, "
              f"old {compared.isin(['old', 'both fine']).mean():.0%} (of compared)")
        old_value = pd.Series([a if k == "old" else b for a, b, k in zip(d[opt_a], d[opt_b], d[a_col])], index=d.index)
        no_cat = compared[old_value[compared.index] == "No category (manual review)"]
        if len(no_cat):
            print(f"  where the old method gave no category ({len(no_cat)}): {no_cat.value_counts().to_dict()}")
            print(f"  excluding those ({len(compared) - len(no_cat)}): "
                  f"{compared.drop(no_cat.index).value_counts().to_dict()}")


if __name__ == "__main__":
    main()
