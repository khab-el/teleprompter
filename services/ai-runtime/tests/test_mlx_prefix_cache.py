from ai_runtime.llm.mlx_provider import MLXProvider


class FakeLayerCache:
    def __init__(self) -> None:
        self.offset = 0

    def trim(self, n: int) -> int:
        n = min(n, self.offset)
        self.offset -= n
        return n


def prepare(provider: MLXProvider, tokens: list[int]) -> int:
    return provider._prepare_cache(
        tokens,
        make_cache=lambda model: [FakeLayerCache()],
        can_trim=lambda cache: True,
        trim=lambda cache, n: cache[0].trim(n),
    )


def test_reuses_common_prefix_and_trims_the_rest():
    p = MLXProvider("/nonexistent", min_reuse_tokens=1)
    assert prepare(p, [1, 2, 3, 4]) == 0
    # Simulate generation: prompt + 2 generated tokens are now in the cache.
    p._cache[0].offset = 6
    p._cache_tokens = [1, 2, 3, 4, 9, 9]
    first_cache = p._cache

    assert prepare(p, [1, 2, 3, 7, 8]) == 3
    assert p._cache is first_cache
    assert p._cache[0].offset == 3


def test_identical_prompt_still_feeds_one_token():
    p = MLXProvider("/nonexistent", min_reuse_tokens=1)
    prepare(p, [1, 2, 3])
    p._cache[0].offset = 3
    p._cache_tokens = [1, 2, 3]
    assert prepare(p, [1, 2, 3]) == 2


def test_no_common_prefix_or_disabled_creates_fresh_cache():
    p = MLXProvider("/nonexistent", min_reuse_tokens=1)
    prepare(p, [1, 2, 3])
    p._cache[0].offset = 3
    p._cache_tokens = [1, 2, 3]
    old = p._cache
    assert prepare(p, [5, 6]) == 0
    assert p._cache is not old

    off = MLXProvider("/nonexistent", reuse_prefix_cache=False, min_reuse_tokens=1)
    off._cache_tokens = [5, 6]
    assert prepare(off, [5, 6, 7]) == 0


def finish(p: MLXProvider, tokens: list[int]) -> None:
    """Simulates a completed generation that left `tokens` in the active cache."""
    p._cache[0].offset = len(tokens)
    p._cache_tokens = list(tokens)


def test_different_prompt_kinds_keep_their_own_cache_slots():
    p = MLXProvider("/nonexistent", cache_slots=2, min_reuse_tokens=3)
    suggestion_a = [1, 1, 1, 1, 5]
    summary = [2, 2, 2, 2, 6]
    suggestion_b = [1, 1, 1, 1, 7]

    prepare(p, suggestion_a)
    finish(p, suggestion_a)
    suggestion_cache = p._cache
    assert prepare(p, summary) == 0  # unrelated prefix: new slot, suggestion slot parked
    finish(p, summary)
    assert prepare(p, suggestion_b) == 4  # suggestion prefix survived the summary call
    assert p._cache is suggestion_cache


def test_short_template_prefix_does_not_steal_another_slot():
    p = MLXProvider("/nonexistent", cache_slots=2, min_reuse_tokens=3)
    suggestion = [0, 0, 1, 1, 1, 1]
    prepare(p, suggestion)
    finish(p, suggestion)
    suggestion_cache = p._cache
    assert prepare(p, [0, 0, 2, 2]) == 0  # only 2 shared tokens: fresh slot, suggestion slot untouched
    assert suggestion_cache[0].offset == len(suggestion)


def test_least_recently_used_slot_is_evicted():
    p = MLXProvider("/nonexistent", cache_slots=2, min_reuse_tokens=3)
    for prompt in ([1, 1, 1, 9], [2, 2, 2, 9], [3, 3, 3, 9]):
        prepare(p, prompt)
        finish(p, prompt)
    assert prepare(p, [3, 3, 3, 8]) == 3  # most recent slot is kept
    assert prepare(p, [2, 2, 2, 8]) == 3  # second slot is kept
    assert prepare(p, [1, 1, 1, 8]) == 0  # oldest slot was evicted
