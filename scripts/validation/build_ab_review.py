#!/usr/bin/env python3
"""Build a blind A/B review sheet comparing two codings of the supplements posts.

Used in November 2026 to compare the earlier keyword-rule coding (status category and target group assigned by
src/clean_supplements.py from the LLM's free-text answers) with the current prompt, where the LLM assigns them itself.
Reviewers see each post's two answers as options A and B in random order, so they can't tell which method gave which.

Three steps, run from the repository root:

    # 1. draw a sample of the final supplement set, stratified by platform, leaving out posts reviewers have seen,
    #    and link its videos into WORK/videos (WORK should be outside the repo: it will hold the key)
    git show b5cf1c8:data/pipeline_stages.xlsx > old_stages.xlsx      # the keyword-rule coding, September 2026
    scripts/validation/build_ab_review.py sample --old-stages old_stages.xlsx \
        --reviewed validation_sample_v1_amore.xlsx --work ../ab_work

    # 2. code the sample with the current prompt
    python3 src/batch_LLM.py --dataset supplements --videos_dir ../ab_work/videos --results_dir ../ab_work/results

    # 3. write the review sheet (to data/validation/) and its key (to WORK, kept out of the repo while reviewing)
    scripts/validation/build_ab_review.py sheet --work ../ab_work --out data/validation/ab_review_v1.xlsx

Score a returned sheet with scripts/validation/score_ab_review.py.
"""
import argparse
import glob
import json
import os
import random
import sys
from datetime import date

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))
from clean_supplements import primary_category, primary_target, STATUS_CATEGORIES, TARGET_GROUPS, UNMATCHED  # noqa: E402

SEED = 20261105
OLD_COLUMNS = ["id", "extractor", "title", "webpage_url", "supplements", "division2_primary_category",
               "division3_primary_target"]


def video_id(path):
    """The platform video ID in a yt-dlp file name: 'Title [ID].ext'."""
    return os.path.basename(path).rsplit("[", 1)[-1].split("]")[0]


def sample(args):
    stages = pd.read_excel(args.old_stages, sheet_name="posts", dtype={"id": str})
    seen = set()
    for path in args.reviewed:
        for sheet in pd.read_excel(path, sheet_name=None, dtype={"video_id": str}).values():
            if "video_id" in sheet:
                seen |= set(sheet.video_id)
    files = {}
    for f in sorted(glob.glob(f"{args.videos_dir}/*.info.json")):
        files.setdefault(video_id(f), f)
    final = stages[stages.in_final_supplement_set == True]  # noqa: E712 (may be read as object dtype)
    pool = final[~final["id"].isin(seen) & final["id"].isin(files)]
    drawn = pool.groupby("extractor").sample(frac=args.n / len(pool), random_state=SEED)
    print(f"final supplement set {len(final)}; not yet reviewed and downloaded {len(pool)}; sampled {len(drawn)} "
          f"{drawn.extractor.value_counts().to_dict()}")

    os.makedirs(f"{args.work}/videos", exist_ok=True)
    for vid in drawn["id"]:
        stem = files[vid][:-len(".info.json")]
        for src in glob.glob(glob.escape(stem) + ".*"):
            dst = f"{args.work}/videos/{os.path.basename(src)}"
            if not os.path.exists(dst):
                os.symlink(os.path.abspath(src), dst)
    drawn[OLD_COLUMNS].to_csv(f"{args.work}/sample.csv", index=False)
    print(f"saved {args.work}/sample.csv and linked the videos into {args.work}/videos")


def show(label):
    if not isinstance(label, str) or not label:
        return "No supplements identified"
    return "No category (manual review)" if label == UNMATCHED else label


def sheet(args):
    drawn = pd.read_csv(f"{args.work}/sample.csv", dtype={"id": str})
    rows = {}
    for f in glob.glob(f"{args.work}/results/*.result.json"):
        result = json.load(open(f))
        rows[video_id(f)] = {k: (str(v) if isinstance(v, (list, dict)) else v) for k, v in result.items()}
    new = pd.DataFrame.from_dict(rows, orient="index")
    new["new_cat"] = new.apply(primary_category, axis=1)
    new["new_tgt"] = new.apply(primary_target, axis=1)
    df = drawn.merge(new[["new_cat", "new_tgt"]], left_on="id", right_index=True, how="inner")
    df["old_cat"], df["old_tgt"] = df.division2_primary_category.map(show), df.division3_primary_target.map(show)
    df["new_cat"], df["new_tgt"] = df.new_cat.map(show), df.new_tgt.map(show)
    same_cat, same_tgt = (df.old_cat == df.new_cat), (df.old_tgt == df.new_tgt)
    print(f"coded by both: {len(df)}; same category {same_cat.mean():.0%}; same target {same_tgt.mean():.0%}")
    review = df[~same_cat | ~same_tgt].sample(frac=1, random_state=SEED).reset_index(drop=True)
    print(f"posts where the category or target differs (for review): {len(review)}")

    rng = random.Random(SEED)
    out, key = [], []
    for i, r in review.iterrows():
        cat_old_first, tgt_old_first = rng.random() < 0.5, rng.random() < 0.5
        cat_a, cat_b = (r.old_cat, r.new_cat) if cat_old_first else (r.new_cat, r.old_cat)
        tgt_a, tgt_b = (r.old_tgt, r.new_tgt) if tgt_old_first else (r.new_tgt, r.old_tgt)
        out.append({
            "post": i + 1, "platform": r.extractor, "webpage_url": r.webpage_url, "title": r.title,
            "Category option A": cat_a, "Category option B": cat_b,
            "REVIEW: better category (A / B / both fine / neither)": "same" if cat_a == cat_b else "",
            "REVIEW: if neither, the right category": "",
            "Target option A": tgt_a, "Target option B": tgt_b,
            "REVIEW: better target (A / B / both fine / neither)": "same" if tgt_a == tgt_b else "",
            "REVIEW: if neither, the right target": "",
            "REVIEW: notes": "",
        })
        key.append({"post": i + 1, "video_id": r.id, "category_A": "old" if cat_old_first else "new",
                    "target_A": "old" if tgt_old_first else "new"})

    definitions = pd.DataFrame(
        [("Status category", c) for c in STATUS_CATEGORIES] + [("Status category", "No category (manual review)")]
        + [("Target group", t) for t in TARGET_GROUPS], columns=["kind", "name"])
    about = pd.DataFrame({"field": ["drawn", "seed", "population", "sampled", "coded by both methods", "shown here",
                                    "how to review"], "value": [
        args.drawn, SEED,
        "posts in the final supplement set (menopause-targeted, de-duplicated, mention supplements), excluding "
        "validation_sample_v1",
        f"{len(drawn)}, stratified by platform",
        f"{len(df)}; category the same for {same_cat.sum()}, target the same for {same_tgt.sum()}",
        f"the {len(review)} posts where the category or the target differs; 'same' marks the half that already agrees",
        "Watch each video. Options A and B come from two coding methods in random order. Mark which category (and "
        "target) is better, 'both fine' if either is acceptable, or 'neither' with the right one. Posts are in random "
        "order, so work from the top and stop whenever you run out of time; what you complete is still a fair sample. "
        "'No category (manual review)' means that method couldn't categorise the post."]})
    with pd.ExcelWriter(args.out) as w:
        pd.DataFrame(out).to_excel(w, sheet_name="ab_review", index=False)
        definitions.to_excel(w, sheet_name="categories", index=False)
        about.to_excel(w, sheet_name="how_this_was_drawn", index=False)
    key_path = f"{args.work}/{os.path.splitext(os.path.basename(args.out))[0]}_key.csv"
    pd.DataFrame(key).to_csv(key_path, index=False)
    print(f"saved {args.out} and its key {key_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    s = steps.add_parser("sample", help="draw the sample and link its videos")
    s.add_argument("--old-stages", required=True, help="pipeline_stages.xlsx holding the earlier coding")
    s.add_argument("--reviewed", nargs="*", default=[], help="review sheets whose posts (video_id) to leave out")
    s.add_argument("--videos-dir", default="supplements_videos")
    s.add_argument("--n", type=int, default=200, help="approximate sample size")
    s.add_argument("--work", required=True, help="folder for the sample, its videos, results and the key")
    s.set_defaults(func=sample)
    t = steps.add_parser("sheet", help="write the review sheet and its key")
    t.add_argument("--work", required=True)
    t.add_argument("--out", required=True, help="review sheet to write, e.g. data/validation/ab_review_v2.xlsx")
    t.add_argument("--drawn", default=date.today().isoformat(), help="date recorded as when the sample was drawn")
    t.set_defaults(func=sheet)
    args = parser.parse_args()
    args.func(args)
