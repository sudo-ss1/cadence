"""Phase 4 real-path: exercise ffmpeg to produce actual HLS output."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from app.services import transcode_service

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not installed"
)


def _make_sample(path: str) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
            "-c:a", "pcm_s16le", path,
        ],
        capture_output=True, check=True, timeout=60,
    )


def test_transcode_produces_three_renditions_and_master(tmp_path):
    src = str(tmp_path / "sample.wav")
    out = str(tmp_path / "hls")
    os.makedirs(out)
    _make_sample(src)

    assert transcode_service.probe_duration(src) == 8
    transcode_service.transcode_to_hls(src, out)

    files = set(os.listdir(out))
    for name in ("master.m3u8", "low.m3u8", "mid.m3u8", "high.m3u8"):
        assert name in files, f"missing {name}"
    # Segments were produced for each rendition.
    assert any(f.startswith("low_") and f.endswith(".ts") for f in files)
    assert any(f.startswith("high_") and f.endswith(".ts") for f in files)

    master = (tmp_path / "hls" / "master.m3u8").read_text()
    assert "#EXT-X-STREAM-INF" in master
    assert "BANDWIDTH=96000" in master
    assert "BANDWIDTH=320000" in master


def test_transcode_raises_on_bad_input(tmp_path):
    bad = str(tmp_path / "notaudio.wav")
    with open(bad, "w") as fh:
        fh.write("this is not audio")
    out = str(tmp_path / "hls")
    os.makedirs(out)

    with pytest.raises(transcode_service.TranscodeError):
        transcode_service.transcode_to_hls(bad, out)
