"""
参考资料索引器 (Collection C)

处理流程：
1. 格式解析（PDF → PyMuPDF, TXT/MD → 直接读取）
2. 文本清洗（去噪声、合并段落）
3. 智能分块（按自然段落边界，chunk_size=800, overlap=150）
4. 元数据标注（domain, era, scope, source_file）
5. 向量化存储 → ChromaDB Collection: user_references
"""

import os
import re
import uuid
from typing import List, Dict, Any, Optional
from pathlib import Path
from loguru import logger


# 文件大小上限 50MB
MAX_FILE_SIZE = 50 * 1024 * 1024

# 支持的文件格式
SUPPORTED_FORMATS = {".pdf", ".txt", ".md", ".epub"}

# 分块参数
CHUNK_SIZE = 800       # 每块字符数
CHUNK_OVERLAP = 150    # 块间重叠字符数

# Collection 名称
COLLECTION_NAME = "user_references"


class ReferenceIndexer:
    """参考资料解析 + 分块 + 向量化引擎"""

    def __init__(self, rag_engine=None, embedding_model=None):
        """
        Args:
            rag_engine: RAGEngine 实例（复用其 ChromaDB 客户端和 Embedding 模型）
            embedding_model: SentenceTransformer 实例（若 rag_engine 为空）
        """
        self.rag_engine = rag_engine
        if rag_engine:
            self.chroma_client = rag_engine.chroma_client
            self.model = rag_engine.model
        else:
            import chromadb
            from chromadb.config import Settings
            self.chroma_client = chromadb.PersistentClient(
                path="./data/chroma",
                settings=Settings(anonymized_telemetry=False),
            )
            self.model = embedding_model
        logger.info(f"[ReferenceIndexer] 初始化完成, collection={COLLECTION_NAME}")

    @property
    def collection(self):
        """获取或创建 user_references 集合（Collection C）"""
        return self.chroma_client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )

    async def index_file(
        self,
        file_path: str,
        project_id: str = "",
        tags: List[str] = None,
        is_global: bool = False,
        domain: str = "",
        era: str = "",
    ) -> Dict[str, Any]:
        """解析并索引单个文件。

        Args:
            file_path: 文件路径
            project_id: 关联的项目ID（is_global=True 时可为空）
            tags: 自定义标签，如 ["明朝", "火器", "军事"]
            is_global: 是否跨项目共享（scope=global 则 project_id 忽略）
            domain: 领域（历史/科技/文化/军事/医学/其他）
            era: 朝代/时代（先秦/汉/唐/宋/明/清/近现代/当代/架空）

        Returns:
            {file_id, chunks_count, indexed_at}
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_FORMATS:
            raise ValueError(f"不支持的文件格式: {suffix}。支持: {SUPPORTED_FORMATS}")

        file_size = path.stat().st_size
        if file_size > MAX_FILE_SIZE:
            raise ValueError(f"文件过大 ({file_size / 1024 / 1024:.1f}MB)，上限 50MB")

        # 1. 解析文件
        text = await self._parse_file(path, suffix)
        if not text or not text.strip():
            raise ValueError(f"文件内容为空或无法解析: {file_path}")

        # 2. 清洗文本
        text = self._clean_text(text)

        # 3. 分块
        chunks = self._chunk_text(text)

        # 4. 生成嵌入并存储
        file_id = str(uuid.uuid4())[:12]
        scope = "global" if is_global else "project"
        tags = tags or []

        stored = 0
        for i, chunk in enumerate(chunks):
            if not chunk.strip():
                continue
            try:
                embedding = await self._get_embedding(chunk)
                chunk_id = f"{file_id}_chunk_{i:05d}"

                self.collection.add(
                    ids=[chunk_id],
                    embeddings=[embedding],
                    documents=[chunk],
                    metadatas=[{
                        "file_id": file_id,
                        "source_file": path.name,
                        "chunk_index": i,
                        "total_chunks": len(chunks),
                        "domain": domain,
                        "era": era,
                        "scope": scope,
                        "project_id": project_id if scope == "project" else "",
                        "tags": ",".join(tags),
                        "format": suffix.lstrip("."),
                    }],
                )
                stored += 1
            except Exception as e:
                logger.error(f"[ReferenceIndexer] chunk {i} 存储失败: {e}")

        logger.info(
            f"[ReferenceIndexer] 文件索引完成: {path.name} → {stored} chunks "
            f"(domain={domain}, scope={scope})"
        )
        return {
            "file_id": file_id,
            "source_file": path.name,
            "chunks_count": stored,
            "total_chars": len(text),
            "domain": domain,
            "era": era,
            "scope": scope,
        }

    async def remove_file(self, file_id: str) -> int:
        """从索引中删除文件的所有 chunks。

        Returns:
            删除的 chunk 数量
        """
        try:
            results = self.collection.get(
                where={"file_id": file_id},
            )
            ids = results.get("ids", [])
            if ids:
                self.collection.delete(ids=ids)
                logger.info(f"[ReferenceIndexer] 已删除 {len(ids)} 条记录 (file_id={file_id})")
            return len(ids)
        except Exception as e:
            logger.error(f"[ReferenceIndexer] 删除失败: {e}")
            return 0

    async def list_files(self, project_id: str = "", scope: str = "") -> List[Dict]:
        """列出已索引的文件（去重）。"""
        try:
            where = {}
            if project_id:
                where["project_id"] = project_id
            if scope:
                where["scope"] = scope

            results = self.collection.get(where=where) if where else self.collection.get()
            metadatas = results.get("metadatas", [])

            seen = set()
            files = []
            for m in metadatas:
                fid = m.get("file_id", "")
                if fid and fid not in seen:
                    seen.add(fid)
                    files.append({
                        "file_id": fid,
                        "source_file": m.get("source_file", ""),
                        "domain": m.get("domain", ""),
                        "era": m.get("era", ""),
                        "scope": m.get("scope", "project"),
                        "project_id": m.get("project_id", ""),
                        "format": m.get("format", ""),
                        "total_chunks": m.get("total_chunks", 0),
                    })
            return files
        except Exception as e:
            logger.error(f"[ReferenceIndexer] 列表查询失败: {e}")
            return []

    async def _parse_file(self, path: Path, suffix: str) -> str:
        """按格式解析文件为纯文本。"""
        if suffix == ".pdf":
            return self._parse_pdf(path)
        elif suffix in (".txt", ".md"):
            return path.read_text(encoding="utf-8", errors="replace")
        elif suffix == ".epub":
            return self._parse_epub(path)
        return ""

    def _parse_pdf(self, path: Path) -> str:
        """使用 PyMuPDF 解析 PDF。"""
        try:
            import fitz
            doc = fitz.open(str(path))
            pages = []
            for page in doc:
                text = page.get_text()
                if text.strip():
                    pages.append(text.strip())
            doc.close()
            return "\n\n".join(pages)
        except ImportError:
            raise ImportError("PDF 解析需要 PyMuPDF: pip install PyMuPDF")
        except Exception as e:
            logger.error(f"[ReferenceIndexer] PDF 解析失败: {e}")
            raise

    def _parse_epub(self, path: Path) -> str:
        """解析 EPUB（简化版：提取纯文本）。"""
        try:
            from ebooklib import epub
            from bs4 import BeautifulSoup

            book = epub.read_epub(str(path))
            chapters = []
            for item in book.get_items():
                if item.get_type() == 9:  # ITEM_DOCUMENT
                    soup = BeautifulSoup(item.get_content(), "html.parser")
                    text = soup.get_text()
                    if text.strip():
                        chapters.append(text.strip())
            return "\n\n".join(chapters)
        except ImportError:
            raise ImportError("EPUB 解析需要 ebooklib + beautifulsoup4: pip install ebooklib beautifulsoup4")
        except Exception as e:
            logger.error(f"[ReferenceIndexer] EPUB 解析失败: {e}")
            raise

    def _clean_text(self, text: str) -> str:
        """清洗文本：去除页眉页脚噪声、规范化空白。"""
        # 移除过短的行（通常是页眉页脚噪声）
        lines = text.split("\n")
        lines = [l for l in lines if len(l.strip()) > 3 or l.strip() == ""]
        # 合并连续空行
        text = "\n".join(lines)
        text = re.sub(r"\n{3,}", "\n\n", text)
        # 规范化空白
        text = re.sub(r"[ \t]+", " ", text)
        return text.strip()

    def _chunk_text(self, text: str) -> List[str]:
        """按自然段落边界分块，保留重叠。"""
        paragraphs = text.split("\n\n")
        chunks = []
        current = ""
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            if len(current) + len(para) + 2 <= CHUNK_SIZE:
                current = (current + "\n\n" + para).strip() if current else para
            else:
                if current:
                    chunks.append(current)
                current = para
        if current:
            chunks.append(current)

        # 构建带重叠的最终块
        if not chunks:
            return []
        if len(chunks) == 1:
            return chunks

        overlapped = []
        for i, chunk in enumerate(chunks):
            if i > 0:
                prev_tail = chunks[i - 1][-CHUNK_OVERLAP:]
                chunk = prev_tail + "\n\n" + chunk
            overlapped.append(chunk)
        return overlapped

    async def _get_embedding(self, text: str) -> List[float]:
        """生成文本向量。"""
        if self.model:
            embedding = self.model.encode(text, convert_to_numpy=True)
            return embedding.tolist()
        raise RuntimeError("Embedding 模型未初始化")


def get_reference_indexer(rag_engine=None):
    """工厂函数：获取 ReferenceIndexer 实例（需要 RAGEngine 提供 ChromaDB 客户端和 Embedding 模型）。"""
    return ReferenceIndexer(rag_engine=rag_engine)
