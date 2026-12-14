import asyncio

from ai_runtime.asr.base import SampleClock
from ai_runtime.audio.queue import BoundedAudioQueue, SequenceTracker
from ai_runtime.contracts.audio_frame import AudioChunk
from ai_runtime.diagnostics.metrics import Metrics


def chunk(seq: int) -> AudioChunk:
    return AudioChunk("s", "remote", seq, seq * 1000, 16000, 1, b"\x00" * 16, 0)


async def test_queue_drops_oldest_and_counts():
    metrics = Metrics()
    q = BoundedAudioQueue("remote", 2, metrics)
    assert q.put_nowait(chunk(1))
    assert q.put_nowait(chunk(2))
    assert not q.put_nowait(chunk(3))
    assert metrics.counter("audio_chunks_dropped_total", source="remote") == 1
    assert (await q.get()).sequence_id == 2
    assert (await q.get()).sequence_id == 3


async def test_queue_close_unblocks_consumer():
    q = BoundedAudioQueue("local", 4, Metrics())
    getter = asyncio.create_task(q.get())
    await asyncio.sleep(0)
    q.close()
    assert await asyncio.wait_for(getter, 1) is None


def test_sequence_tracker_detects_gaps_and_reordering():
    t = SequenceTracker()
    assert t.check(0).ok
    assert t.check(1).ok
    gap = t.check(4)
    assert not gap.ok and gap.missing == 2
    assert t.check(3).duplicate_or_reordered
    assert t.check(4).duplicate_or_reordered
    assert t.check(5).ok


def test_sample_clock_reanchors_after_gap():
    clock = SampleClock(16000)
    clock.add_chunk(1_000_000_000, 1600)
    # A chunk was lost: the next chunk arrives 200 ms later, not 100 ms.
    clock.add_chunk(1_200_000_000, 1600)
    assert clock.timestamp_at(800) == 1_050_000_000
    assert clock.timestamp_at(1600) == 1_200_000_000
    assert clock.timestamp_at(2400) == 1_250_000_000
