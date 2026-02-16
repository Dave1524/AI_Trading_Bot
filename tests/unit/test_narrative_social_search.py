"""Unit tests for narrative social search interface (SPEC-005 FR-01, AC-04)."""

import pytest

from narrative.social_search import (
    SocialPost,
    SocialSearchInterface,
    StubSocialSearch,
)


class TestSocialPost:
    """Test SocialPost dataclass."""

    def test_creation(self):
        post = SocialPost(
            text="Bitcoin is going up!",
            source="x",
            timestamp=1700000000.0,
            velocity_score=0.8,
        )
        assert post.text == "Bitcoin is going up!"
        assert post.source == "x"
        assert post.velocity_score == 0.8


class TestStubSocialSearch:
    """Test MVP stub that returns empty (AC-04)."""

    def test_stub_returns_empty_list(self):
        stub = StubSocialSearch()
        results = stub.search(["bitcoin", "election"], "m1")
        assert results == []

    def test_stub_is_not_available(self):
        stub = StubSocialSearch()
        assert stub.is_available() is False

    def test_stub_with_empty_keywords(self):
        stub = StubSocialSearch()
        results = stub.search([], "m1")
        assert results == []

    def test_stub_is_social_search_interface(self):
        stub = StubSocialSearch()
        assert isinstance(stub, SocialSearchInterface)


class TestSocialSearchInterface:
    """Test that the interface contract is enforced."""

    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            SocialSearchInterface()

    def test_custom_implementation(self):
        class MockSearch(SocialSearchInterface):
            def search(self, keywords, market_id):
                return [SocialPost("test", "mock", 1.0, 0.5)]

            def is_available(self):
                return True

        mock = MockSearch()
        assert mock.is_available() is True
        results = mock.search(["btc"], "m1")
        assert len(results) == 1
        assert results[0].source == "mock"
