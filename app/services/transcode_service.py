"""ffmpeg orchestration for adaptive-bitrate HLS output.

Three AAC renditions (96k / 160k / 320k) with 6-second segments, plus a master
playlist. 6s matches Apple's HLS reference examples — a reasonable default that
balances bitrate-switch latency against HTTP overhead.
"""
from __future__ import annotations

import json
import subprocess

# (name, audio bitrate, advertised bandwidth for the master playlist)
RENDITIONS = [
    ("low", "96k", 96_000),
    ("mid", "160k", 160_000),
    ("high", "320k", 320_000),
]
SEGMENT_SECONDS = 6

# Stable string identifying the transcode profile; folded into the content
# address so a profile change produces a new immutable output path.
FFMPEG_PROFILE = f"aac-hls-v1:{'/'.join(b for _, b, _ in RENDITIONS)}:{SEGMENT_SECONDS}s"


class TranscodeError(Exception):
    pass


def probe_duration(src_path: str) -> int | None:
    try:
        out = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "json", src_path,
            ],
            capture_output=True, text=True, timeout=60, check=True,
        )
        return int(float(json.loads(out.stdout)["format"]["duration"]))
    except (subprocess.SubprocessError, KeyError, ValueError):
        return None


def transcode_to_hls(src_path: str, out_dir: str) -> None:
    """Produce per-rendition playlists + segments and a master.m3u8 in out_dir.

    Raises ``TranscodeError`` on any ffmpeg failure so the caller can retry or
    mark the track failed.
    """
    for name, bitrate, _ in RENDITIONS:
        cmd = [
            "ffmpeg", "-y", "-i", src_path,
            "-vn", "-c:a", "aac", "-b:a", bitrate,
            "-hls_time", str(SEGMENT_SECONDS),
            "-hls_playlist_type", "vod",
            "-hls_segment_filename", f"{out_dir}/{name}_%03d.ts",
            f"{out_dir}/{name}.m3u8",
        ]
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=True)
        except subprocess.CalledProcessError as exc:
            raise TranscodeError(f"ffmpeg failed for {name}: {exc.stderr[-500:]}") from exc
        except subprocess.SubprocessError as exc:
            raise TranscodeError(f"ffmpeg error for {name}: {exc}") from exc

    _write_master(out_dir)


def _write_master(out_dir: str) -> None:
    lines = ["#EXTM3U", "#EXT-X-VERSION:3"]
    for name, _, bandwidth in RENDITIONS:
        lines.append(f"#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},CODECS=\"mp4a.40.2\"")
        lines.append(f"{name}.m3u8")
    with open(f"{out_dir}/master.m3u8", "w") as fh:
        fh.write("\n".join(lines) + "\n")
