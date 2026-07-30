from algorithm_api.settings import AlgorithmSettings


def test_embedding_dimensions_accepts_the_environment_string(monkeypatch) -> None:
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1536")

    assert AlgorithmSettings().embedding_dimensions == 1536
