#!/usr/bin/env bash
# download_videos.sh — Download a dataset's videos with yt-dlp.
#
# Usage:
#   scripts/download_videos.sh DATASET [--slow]
#
# Splits data/DATASET.csv's links by platform and downloads each platform's links in parallel chunks into
# DATASET_videos/ (which can be a symlink to a bigger disk), writing an .info.json beside each video. A shared
# download archive (downloads/DATASET/archive.txt) records finished videos, so a rerun only fetches what's new or
# previously failed; the first run builds it from any videos already in DATASET_videos/. Logs go in downloads/DATASET/.
#
# Videos are fetched at up to 720p, preferring H.264: smaller files, and no AV1, which the LLM server can't decode.
#
# --slow   one process per platform with long pauses between videos, for a retry once YouTube's "confirm you're not a
#          bot" checks or Facebook's login walls (signs of requesting too fast) have eased; best a few hours later
#
# Environment variables:
#   MIN_FREE_GB  stop downloading if the videos folder's disk has less free space than this (default: 20)

set -euo pipefail

DATASET="${1:?Usage: $0 DATASET [--slow]}"
SLOW="${2:-}"
MIN_FREE_GB="${MIN_FREE_GB:-20}"

cd "$(dirname "${BASH_SOURCE[0]}")/.."
WORK="downloads/$DATASET"
VIDEOS="${DATASET}_videos"
mkdir -p "$WORK" "$VIDEOS"

# one link list per platform, and the archive (seeded from videos already downloaded)
python3 - "$DATASET" "$WORK" "$VIDEOS" <<'EOF'
import glob, json, os, sys
import pandas as pd
dataset, work, videos = sys.argv[1:]
links = pd.read_csv(f"data/{dataset}.csv")
for source, group in links.groupby("source"):
    group.link.to_csv(f"{work}/{source.lower()}.txt", index=False, header=False)
    print(f"{source}: {len(group)} links")
archive = f"{work}/archive.txt"
if not os.path.exists(archive):
    entries = set()
    for path in glob.glob(f"{videos}/*.info.json"):
        try:
            info = json.load(open(path))
            entries.add(f"{info['extractor_key'].lower()} {info['id']}")
        except (ValueError, KeyError, OSError):
            pass
    open(archive, "w").write("".join(f"{e}\n" for e in sorted(entries)))
    print(f"Archive started from {len(entries)} videos already downloaded")
EOF

# parallel chunks per platform; fewer for YouTube, which bot-blocks parallel downloads, and for small platforms
declare -A CHUNKS=([youtube]=2 [facebook]=4 [instagram]=3 [tiktok]=2)
for platform in youtube tiktok facebook instagram; do
    links="$WORK/$platform.txt"
    [[ -s "$links" ]] || continue
    if [[ "$SLOW" == "--slow" ]]; then
        chunks=1
        pause="--sleep-requests 5 --sleep-interval 20 --max-sleep-interval 40"
    else
        chunks=${CHUNKS[$platform]}
        pause=""
        [[ $platform == instagram || $platform == facebook ]] && pause="--sleep-requests 1 --sleep-interval 1 --max-sleep-interval 3"
    fi
    rm -f "$WORK/$platform".chunk*
    split -e -n "r/$chunks" -d "$links" "$WORK/$platform.chunk"
    for chunk in "$WORK/$platform".chunk??; do
        # shellcheck disable=SC2086
        yt-dlp --download-archive "$WORK/archive.txt" --write-info-json \
            --output "%(title).100B [%(id)s].%(ext)s" --paths "$VIDEOS" \
            -S "res:720,vcodec:h264" --max-filesize 200M \
            --ignore-errors --no-progress $pause \
            --batch-file "$chunk" > "$chunk.log" 2>&1 &
    done
done

# stop if the disk runs low
while [[ -n "$(jobs -rp)" ]]; do
    free=$(df --output=avail -BG "$VIDEOS/" | tail -1 | tr -dc 0-9)
    if (( free < MIN_FREE_GB )); then
        echo "Stopping: only ${free}G free"
        kill $(jobs -rp) 2> /dev/null || true
    fi
    sleep 10
done
wait || true

echo "Downloaded (in the archive): $(wc -l < "$WORK/archive.txt") videos"
echo "Errors by kind:"
cat "$WORK"/*.chunk??.log 2>/dev/null | grep '^ERROR' | sed -E 's/\[[a-z:]+\] [A-Za-z0-9_-]+: //I; s#https?://[^ ]+#URL#g' \
    | cut -c1-100 | sort | uniq -c | sort -rn | head -8 || true
