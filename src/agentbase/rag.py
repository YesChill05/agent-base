import importlib
import os
from pathlib import Path

from .config import ConfigurationError

EXTRA_HINT = "缺少 rag 依赖，请执行 uv sync --locked --extra rag"
SUFFIXES = (".md", ".txt")
CHUNK_SIZE = 800


def require_extra():
    try:
        for name in ("qdrant_client", "agentscope.embedding", "agentscope.rag",
                     "agentscope.middleware"):
            importlib.import_module(name)
    except ImportError:
        raise ConfigurationError(EXTRA_HINT) from None


def embedding_model(settings):
    from agentscope.credential import OllamaCredential, OpenAICredential
    from agentscope.embedding import OllamaEmbeddingModel, OpenAIEmbeddingModel

    if settings.provider == "openai":
        if settings.host is not None:
            raise ConfigurationError("rag.embedding.host 仅支持 provider 为 ollama")
        if settings.base_url is not None and not settings.base_url.startswith(("http://", "https://")):
            raise ConfigurationError("rag.embedding.base_url 必须以 http:// 或 https:// 开头")
        name = settings.api_key_env or "OPENAI_API_KEY"
        key = os.getenv(name)
        if not key:
            raise ConfigurationError(f"缺少环境变量 {name}")
        options = {"api_key": key}
        if settings.base_url is not None:
            options["base_url"] = settings.base_url
        credential, model_class = OpenAICredential, OpenAIEmbeddingModel
    else:
        if settings.base_url is not None:
            raise ConfigurationError("rag.embedding.base_url 不适用于当前供应商")
        options = {} if settings.host is None else {"host": settings.host}
        credential, model_class = OllamaCredential, OllamaEmbeddingModel
    try:
        return model_class(credential=credential(**options), model=settings.name,
                           dimensions=settings.dimensions)
    except Exception:
        raise ConfigurationError("向量模型初始化失败，请检查 rag.embedding 配置") from None


def qdrant_url(settings):
    url = os.getenv(settings.url_env)
    if not url:
        raise ConfigurationError(f"缺少环境变量 {settings.url_env}")
    if not url.startswith(("http://", "https://")):
        raise ConfigurationError("rag.url_env 指定的地址必须以 http:// 或 https:// 开头")
    return url


def build_knowledge_base(url, collection, embedding_model, description="产品手册"):
    from agentscope.rag import KnowledgeBase, QdrantStore

    return KnowledgeBase(
        name=collection, description=description, embedding_model=embedding_model,
        vector_store=QdrantStore(url=url), collection=collection,
    )


def build_middleware(url, collection, embedding_model, mode):
    from agentscope.middleware import RAGMiddleware

    kb = build_knowledge_base(url, collection, embedding_model)
    return RAGMiddleware(knowledge_bases=[kb], parameters=RAGMiddleware.Parameters(mode=mode))


def prepare(settings):
    require_extra()
    model = embedding_model(settings.embedding)
    return qdrant_url(settings), model


async def agent_options(settings):
    """Options for create_agent_async: RAG middleware and, in agentic mode, its tools."""
    from agentscope.tool import Toolkit

    url, model = prepare(settings)
    middleware = build_middleware(url, settings.collection, model, settings.mode)
    options = {"middlewares": [middleware]}
    if settings.mode == "agentic":
        toolkit = Toolkit()
        try:
            for tool in await middleware.list_tools():
                await toolkit.add_tool(tool)
        except ImportError:
            raise ConfigurationError(EXTRA_HINT) from None
        options["toolkit"] = toolkit
    return options


def split(text):
    """Blank-line paragraphs, each hard-cut to CHUNK_SIZE characters."""
    paragraphs, lines = [], []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n"):
        if line.strip():
            lines.append(line)
        elif lines:
            paragraphs.append("\n".join(lines))
            lines = []
    if lines:
        paragraphs.append("\n".join(lines))
    return [item[start:start + CHUNK_SIZE]
            for item in paragraphs for start in range(0, len(item), CHUNK_SIZE)]


def collect(inputs):
    """(source, path) pairs: a file keeps its name; a directory is walked in relative-path order."""
    found = []
    for item in map(Path, inputs):
        if item.is_dir():
            files = sorted((path.relative_to(item).as_posix(), path)
                           for path in item.rglob("*") if path.is_file())
            found += [pair for pair in files if pair[0].endswith(SUFFIXES)]
        elif item.is_file():
            if item.name.endswith(SUFFIXES):
                found.append((item.name, item))
        else:
            raise FileNotFoundError("input path not found")
    return found


def documents(inputs):
    from agentscope.message import TextBlock
    from agentscope.rag import Chunk

    result = []
    for source, path in collect(inputs):
        pieces = split(path.read_text(encoding="utf-8"))
        if pieces:
            result.append([
                Chunk(content=TextBlock(text=text), source=source, chunk_index=index,
                      total_chunks=len(pieces))
                for index, text in enumerate(pieces)
            ])
    if not result:
        raise ValueError("no valid documents")
    return result


async def ingest(settings, inputs):
    url, model = prepare(settings)
    kb = build_knowledge_base(url, settings.collection, model)
    batch = documents(inputs)
    try:
        await kb.ensure_collection()
        for chunks in batch:
            await kb.insert_document(chunks)
    except ImportError:
        raise ConfigurationError(EXTRA_HINT) from None
    return len(batch), sum(map(len, batch))
