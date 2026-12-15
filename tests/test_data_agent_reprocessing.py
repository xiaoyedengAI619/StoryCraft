"""重处理时的索引替换与统计回归，不访问真实项目。"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.services.data_agent import DataAgent
from app.pydantic_models.state_models import ProjectState, ChapterMeta, Hook


async def test_reprocessing_keeps_new_rag_and_replaces_word_count():
    hook = {"type": "悬念钩", "strength": "strong", "content": "有人敲门", "genre_fit": True}
    state = ProjectState(project_id="p")
    state.chapter_meta[1] = ChapterMeta(chapter_number=1, hook=Hook(**hook), strand="quest", ending_emotion="期待", word_count=100)
    state.total_words = 100
    manager = SimpleNamespace(load_state=AsyncMock(return_value=state), save_state=AsyncMock(), _update_strand_stats=Mock(), _check_strand_warnings=Mock(return_value=[]))
    agent = DataAgent(None, None, manager, None, None)
    agent.analyzer.analyze = AsyncMock(return_value={"hook": hook, "strand": "quest", "ending_emotion": "期待", "cool_points": [], "entities": [], "foreshadowing": []})
    agent._get_chapter_hash = AsyncMock(return_value=None)
    agent._save_chapter_hash = AsyncMock()
    agent._update_entities = AsyncMock(return_value=0)
    indexed = []
    async def insert(*args):
        indexed.append("新正文索引")
    async def cleanup(*args):
        indexed.clear()
    agent._update_rag = insert
    agent._cleanup_rag_for_chapter = cleanup
    await agent.process_chapter("p", 1, "新正文")
    assert indexed == ["新正文索引"]
    assert state.total_words == len("新正文")


async def test_failed_rag_update_is_not_cached_as_success():
    agent = DataAgent(None, None, None, SimpleNamespace(add_document=AsyncMock(side_effect=RuntimeError("索引不可用"))), None)
    with pytest.raises(RuntimeError, match="索引不可用"):
        await agent._update_rag("p", 1, "正文", {"ending_emotion": "期待", "hook": {"content": "敲门"}, "strand": "quest"})


def test_rag_swap_preserves_embeddings_and_chapter_identity():
    import chromadb
    from uuid import uuid4
    from app.rag.engine import RAGEngine
    engine = RAGEngine.__new__(RAGEngine)
    engine.chroma_client = chromadb.EphemeralClient()
    pid = "test_" + uuid4().hex
    coll = engine._get_collection(f"project_{pid}_content")
    try:
        coll.add(ids=["chapter_1_summary","chapter_2_chunk_0"], embeddings=[[1.,0.],[0.,1.]],
                 documents=["第1章核心：甲","乙"], metadatas=[{"chapter":1,"type":"summary"},{"chapter":2,"type":"content_chunk"}])
        for _ in range(2):
            engine.remap_chapters(pid, {1:("c1",2), 2:("c2",1)})
        result = coll.get(where={"chapter":2}, include=["documents","metadatas","embeddings"])
        assert result["documents"] == ["第2章核心：甲"]
        assert result["metadatas"][0]["chapter_id"] == "c1"
        assert list(result["embeddings"][0]) == [1.,0.]
        assert coll.get(where={"chapter":1})["documents"] == ["乙"]
    finally:
        engine.chroma_client.delete_collection(coll.name)


def test_rag_cleanup_targets_real_collection_and_exact_chapter():
    import chromadb
    from uuid import uuid4
    from app.rag.engine import RAGEngine
    engine = RAGEngine.__new__(RAGEngine)
    engine.chroma_client = chromadb.EphemeralClient()
    project_id = "test_" + uuid4().hex
    collection = engine._get_collection(f"project_{project_id}_content")
    collection.add(ids=["chapter_1_chunk_0", "chapter_10_chunk_0", "chapter_11_chunk_0"],
                   embeddings=[[1.0, 0.0]] * 3, metadatas=[{"chapter": n} for n in (1, 10, 11)])
    try:
        assert engine.delete_by_chapter(project_id, 1) == 1
        assert set(collection.get()["ids"]) == {"chapter_10_chunk_0", "chapter_11_chunk_0"}
    finally:
        engine.chroma_client.delete_collection(collection.name)


def test_rag_cleanup_propagates_database_error():
    from app.rag.engine import RAGEngine
    engine = RAGEngine.__new__(RAGEngine)
    engine.chroma_client = SimpleNamespace(get_or_create_collection=Mock(side_effect=RuntimeError("索引故障")))
    with pytest.raises(RuntimeError, match="索引故障"):
        engine.delete_by_chapter("p", 1)


async def test_rag_cleanup_is_skipped_while_chapter_index_remap_is_pending():
    """重排后索引待重映射时，按新章号删除会删到别的章节，必须先跳过。"""
    from contextlib import contextmanager
    from app.db.models import PendingChapterIndex

    class _PendingSession:
        def get(self, model, key):
            assert model is PendingChapterIndex and key == "p"
            return object()

    class _EmptySession:
        def get(self, model, key):
            return None

    @contextmanager
    def pending_session():
        yield _PendingSession()

    @contextmanager
    def empty_session():
        yield _EmptySession()

    engine = SimpleNamespace(delete_by_chapter=Mock(return_value=1))
    pending_agent = DataAgent(SimpleNamespace(get_session=pending_session), None, None, engine, None)
    await pending_agent._cleanup_rag_for_chapter("p", 2)
    engine.delete_by_chapter.assert_not_called()

    clean_agent = DataAgent(SimpleNamespace(get_session=empty_session), None, None, engine, None)
    await clean_agent._cleanup_rag_for_chapter("p", 2)
    engine.delete_by_chapter.assert_called_once_with("p", 2)
