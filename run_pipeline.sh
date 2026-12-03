#!/usr/bin/env bash
# run_pipeline.sh — Run the full data collection and analysis pipeline.
#
# Steps:
#   0. (with --scrape) Scrape the Google search results (run_googlesearch.py)
#   1. Download videos with yt-dlp (scripts/download_videos.sh)
#   2. Run batch LLM analysis (batch_LLM.py)
#   3. Join results into Excel files (join_results.py)
#   4. Commit and push changes back to the repository (skip with --no-push)
#
# Usage:
#   ./run_pipeline.sh [--scrape] [--no-push] [timeout|supplements|distress|all]
#
# The dataset argument selects which dataset to process (default: all). Every step resumes: the download archive skips
# videos already downloaded and batch_LLM.py skips videos already coded, so a stopped run can just be started again.
# To re-code a dataset with a changed prompt, first move its results folder ({dataset}_results) aside.
#
# Environment variables:
#   LLM_PYTHONPATH  — PYTHONPATH for the LLM step only, if its packages (openai, ffmpeg-python) are installed in a
#                     separate folder, e.g. LLM_PYTHONPATH=.venv/llm-deps (kept away from the scraper, whose
#                     selenium can break on that folder's newer packages)
#   GIT_USER_NAME   — Name to use for the git commit (default: "pipeline-bot")
#   GIT_USER_EMAIL  — Email to use for the git commit (default: "pipeline-bot@users.noreply.github.com")

set -euo pipefail

SCRAPE=false
PUSH=true
DATASET="all"
for arg in "$@"; do
    case "$arg" in
        --scrape) SCRAPE=true ;;
        --no-push) PUSH=false ;;
        timeout|supplements|distress|all) DATASET="$arg" ;;
        *) echo "Usage: $0 [--scrape] [--no-push] [timeout|supplements|distress|all]"; exit 1 ;;
    esac
done

if [[ "$DATASET" == "all" ]]; then
    DATASETS=("timeout" "supplements" "distress")
else
    DATASETS=("$DATASET")
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ---------------------------------------------------------------------------
# Step 0: Scrape Google search results
# ---------------------------------------------------------------------------
if $SCRAPE; then
    echo "=== Step 0: Scraping Google search results ==="
    # Chrome needs a display; xvfb-run provides a virtual one on a server
    XVFB=""
    command -v xvfb-run > /dev/null && XVFB="xvfb-run --auto-servernum --server-args=-screen 0 1920x1080x24"
    $XVFB python3 src/run_googlesearch.py --dataset "${DATASETS[@]}" --retries 6 --delay 45
fi

# ---------------------------------------------------------------------------
# Step 1: Download videos with yt-dlp
# ---------------------------------------------------------------------------
echo ""
echo "=== Step 1: Downloading videos with yt-dlp ==="
for ds in "${DATASETS[@]}"; do
    echo "Downloading $ds videos to ${ds}_videos ..."
    scripts/download_videos.sh "$ds"
done

# ---------------------------------------------------------------------------
# Step 2: Run batch LLM analysis
# ---------------------------------------------------------------------------
echo ""
echo "=== Step 2: Running batch LLM analysis ==="
for ds in "${DATASETS[@]}"; do
    echo "Processing $ds dataset with batch_LLM.py ..."
    # 8 workers matches the vLLM server's --max-num-seqs; more would only queue
    PYTHONPATH="${LLM_PYTHONPATH:-${PYTHONPATH:-}}" python3 src/batch_LLM.py --dataset "$ds" --max_workers 8
done

# ---------------------------------------------------------------------------
# Step 3: Join results into Excel files
# ---------------------------------------------------------------------------
echo ""
echo "=== Step 3: Joining results into Excel files ==="
python3 src/join_results.py --dataset "$DATASET"

# ---------------------------------------------------------------------------
# Step 4: Commit and push
# ---------------------------------------------------------------------------
if ! $PUSH; then
    echo ""
    echo "Pipeline complete (results not committed: --no-push)."
    exit 0
fi

echo ""
echo "=== Step 4: Committing and pushing results ==="

git config user.name  "${GIT_USER_NAME:-pipeline-bot}"
git config user.email "${GIT_USER_EMAIL:-pipeline-bot@users.noreply.github.com}"

# README.md carries the scraper's dataset statistics
git add data/*.xlsx data/*.csv data/*.txt README.md 2>/dev/null || true

if git diff --cached --quiet; then
    echo "Nothing to commit — all results are already up to date."
else
    TIMESTAMP="$(date -u '+%Y-%m-%d %H:%M:%S UTC')"
    git commit -m "chore: update LLM results [$TIMESTAMP]"
    # Rebase onto the daily scraper's commits; if both changed the same CSV, resolve the conflict and push by hand
    git pull --rebase --autostash
    git push
    echo "Changes committed and pushed."
fi

echo ""
echo "Pipeline complete."
