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
    p = MLXProvider("/nonexistent")
    assert prepare(p, [1, 2, 3, 4]) == 0
    # Simulate generation: prompt + 2 generated tokens are now in the cache.
    p._cache[0].offset = 6
    p._cache_tokens = [1, 2, 3, 4, 9, 9]
    first_cache = p._cache

    assert prepare(p, [1, 2, 3, 7, 8]) == 3
    assert p._cache is first_cache
    assert p._cache[0].offset == 3


def test_identical_prompt_still_feeds_one_token():
    p = MLXProvider("/nonexistent")
    prepare(p, [1, 2, 3])
    p._cache[0].offset = 3
    p._cache_tokens = [1, 2, 3]
    assert prepare(p, [1, 2, 3]) == 2


def test_no_common_prefix_or_disabled_creates_fresh_cache():
    p = MLXProvider("/nonexistent")
    prepare(p, [1, 2, 3])
    p._cache[0].offset = 3
    p._cache_tokens = [1, 2, 3]
    old = p._cache
    assert prepare(p, [5, 6]) == 0
    assert p._cache is not old

    off = MLXProvider("/nonexistent", reuse_prefix_cache=False)
    off._cache_tokens = [5, 6]
    assert prepare(off, [5, 6, 7]) == 0
