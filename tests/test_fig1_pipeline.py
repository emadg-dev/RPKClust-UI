from __future__ import annotations

from dataclasses import replace

import pytest
from rpkclust.io.loader import load_hex_lines
from rpkclust.config import Config
from rpkclust.pipeline import run_pipeline


def figure_text() -> str:
    # 8 messages from the toy trace
    # m1: Read, m2: Response, m3: Read, m4: Response,
    # m5: Write, m6: Response, m7: Write, m8: Response
    fig1_hex = """
    05 64 0b c4 44 33 33 44 ac d1 c6 c5 01 3c 00 00 93 24 Read
    05 64 0a 44 33 44 44 33 6e 25 e0 c5 81 00 00 02 ee Response
    05 64 0b c4 44 33 33 44 ac d1 c7 c6 01 3c 00 00 7e f4 Read
    05 64 0a 44 33 44 44 33 6e 25 e1 c6 81 00 00 45 c7 Response
    05 64 0b c4 44 33 33 44 ac d1 c8 c7 02 50 01 2b 00 00 Write
    05 64 0a 44 33 44 44 33 6e 25 e2 c7 81 00 00 a7 60 Response
    05 64 0d c4 44 33 33 44 6d c3 c6 c6 02 50 01 00 00 00 00 34 Write
    05 64 0b 44 33 44 44 33 7c ae c6 c6 81 00 00 00 36 71 Response
    """
    return fig1_hex


def test_fig1_historical_partition() -> None:
    fig1_hex = figure_text()
    cfg = Config(method="legacy", hex_mode="alternate")
    cfg.stage1_normalize = False
    cfg.prob_clip = None
    trace = load_hex_lines(fig1_hex, cfg)
    assert len(trace.messages) == 8

    res = run_pipeline(trace, cfg)

    # 1. Boundary must cover FOR (B >= 13)
    assert res.boundary.B >= 13

    # 2. Offset 12 must be present in candidate pool
    offsets_len = [(c.offset, c.length) for c in res.candidates]
    assert (12, 1) in offsets_len

    # 3. Check clustering on offset 12
    # Client requests m1, m3 (0x01) -> Cluster A; m5, m7 (0x02) -> Cluster B
    # Server responses m2, m4, m6, m8: keyword at offset 2 splits responses (3 with 0x0a44, 1 with 0x0b44)
    c_m1 = res.clusters[0]
    c_m2 = res.clusters[1]
    c_m3 = res.clusters[2]
    c_m4 = res.clusters[3]
    c_m5 = res.clusters[4]
    c_m6 = res.clusters[5]
    c_m7 = res.clusters[6]
    c_m8 = res.clusters[7]

    # Per-direction clusters:
    # c2s: m1,m3 (0x01) -> Cluster A; m5,m7 (0x02) -> Cluster B
    # s2c: keyword at offset 2 splits responses (3 with 0x0a44, 1 with 0x0b44)
    # m1 and m3 (both c2s, value 0x01) must share same cluster
    assert c_m1 == c_m3
    # m5 and m7 (both c2s, value 0x02) must share same cluster
    assert c_m5 == c_m7
    # m2, m4, m6 share same cluster (0x0a44 at offset 2)
    assert c_m2 == c_m4 == c_m6
    # m8 has different value at offset 2 (0x0b44)
    assert c_m8 != c_m2

    # c2s clusters != s2c clusters
    assert c_m1 != c_m5
    assert c_m1 != c_m2
    assert c_m5 != c_m2
    # Also verify c2s and s2c are separated
    assert c_m1.startswith("c2s_")
    assert c_m2.startswith("s2c_")


@pytest.fixture(scope="module")
def figure_result():
    cfg = Config(hex_mode="alternate")
    return run_pipeline(load_hex_lines(figure_text(), cfg), cfg)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="R Fig. 7 partition not reproduced")
def test_paper_partition(figure_result) -> None:
    labels = figure_result.clusters
    groups = {frozenset(i + 1 for i, c in labels.items() if c == key) for key in labels.values()}
    assert groups == {frozenset([1, 3]), frozenset([5, 7]), frozenset([2, 4, 6, 8])}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="R Fig. 7 exact keyword not reproduced")
def test_paper_keyword(figure_result) -> None:
    assert {d: (k.candidate.offset, k.candidate.length) for d, k in figure_result.keywords.items()} == {
        "c2s": (12, 1),
        "s2c": (12, 1),
    }


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="R Fig. 7 scores not reproduced")
def test_paper_quality(figure_result) -> None:
    assert list(figure_result.diagnostics["metrics"].values()) == pytest.approx([1, 1, 1])


def test_permuting_labels_keeps_inference(figure_result) -> None:
    cfg = Config(hex_mode="alternate")
    trace = load_hex_lines(figure_text(), cfg)
    for labels in ([None] * 8, [m.label for m in reversed(trace.messages)]):
        rows = [replace(m, label=lbl) for m, lbl in zip(trace.messages, labels)]
        actual = run_pipeline(replace(trace, messages=rows), cfg)
        assert actual.boundary == figure_result.boundary
        assert actual.candidates == figure_result.candidates
        assert actual.keywords == figure_result.keywords
        assert actual.clusters == figure_result.clusters
