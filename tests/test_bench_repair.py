"""Synthetic controls for the offline keyword experiment."""

from __future__ import annotations

from bench_repair import _score, propose
from rpkclust.config import Config
from rpkclust.model import Candidate, Message


def test_short_and_truncated_samples_keep_the_original() -> None:
    winner = Candidate("FOR", 0, 2)
    for data in ([b"ab"] * 31, [b"ab"] * 50 + [b"a"]):
        assert all(c.field == winner for c in propose(data, 2, winner, Config()))


def test_fragmented_counter_can_search_past_boundary() -> None:
    data = [bytes([i, i % 3]) for i in range(90)]
    choices = propose(data, 1, Candidate("FOR", 0, 1), Config())
    assert choices[-1].reason == "fragmentation"
    assert choices[-1].field == Candidate("FOR", 1, 1)


def test_guard_keeps_moderately_diverse_winner() -> None:
    winner = Candidate("FOR", 1, 1)
    data = [bytes([i % 3, i % 12]) for i in range(100)]
    _, _, broad, guard, final = propose(data, 2, winner, Config())
    assert broad.reason == "fragmentation"
    assert guard.field == final.field == winner


def test_length_evidence_needs_variable_sizes_and_nearby_replacement() -> None:
    winner = Candidate("FOR", 0, 2)
    fixed = [bytes([0, i % 4]) for i in range(100)]
    assert propose(fixed, 2, winner, Config())[-1].field == winner
    data = [bytes([i % 5, i % 3]) + bytes(i % 5) for i in range(100)]
    assert propose(data, 2, winner, Config())[-1].field == Candidate("FOR", 1, 1)
    distant = [bytes([i % 5, 0, 0, i % 3]) + bytes(i % 5) for i in range(100)]
    assert propose(distant, 4, winner, Config())[-1].field == winner


def test_shorter_prefix_still_counts_as_partial_for_masked_bits() -> None:
    data = [bytes([i % 4, int(i == 0)]) for i in range(100)]
    candidate = propose(data, 2, Candidate("FOR", 0, 2), Config())[-1]
    assert candidate.reason == "prefix"
    messages = [Message(i, d, label=str(d[0])) for i, d in enumerate(data)]
    ref = {"valid": True, "offset": 0, "length": 1, "mask": 3}
    metrics = _score(messages, [ref] * len(data), {"both": candidate})
    assert metrics["v"] == 1
    assert metrics["exact"] == 0
    assert metrics["partial"] == 100


def test_tlv_needs_a_chain_and_checks_the_learned_header_on_new_rows() -> None:
    data = [bytes([19, 1, i % 3, 10, 2, 0, 0, 11, 3, 0, 0, 0]) for i in range(100)]
    winner = Candidate("FOR", 0, 1)
    item = propose(data + [b"\xff"], 1, winner, Config())[-1]
    assert item.reason == "option" and item.field.offset == 2
    assert item.present(data[0]) and not item.present(b"\x10\x01\x00")
    assert propose([d[:-1] for d in data], 1, winner, Config())[-1].reason != "option"
