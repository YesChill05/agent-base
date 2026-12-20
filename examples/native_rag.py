from agentscope.middleware import RAGMiddleware
from agentscope.rag import KnowledgeBase, QdrantStore


def native_rag(url, collection, embedding_model, mode):
    """Use the same model and dimensions as the existing collection."""
    return middleware(QdrantStore(url=url), collection, embedding_model, mode)


def middleware(store, collection, embedding_model, mode):
    kb = KnowledgeBase(
        name=collection, description="产品手册",
        embedding_model=embedding_model, vector_store=store, collection=collection,
    )
    return RAGMiddleware(
        knowledge_bases=[kb], parameters=RAGMiddleware.Parameters(mode=mode)
    )
