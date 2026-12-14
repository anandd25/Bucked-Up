"""One-off: create the Pinecone index if needed and load the shared "_global" merchant seeds (pre-trained embeddings, no training).

    python scripts/seed_vectors.py
Requires PINECONE_API_KEY in the environment or .env.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.domain.categorise import seed_global  # noqa: E402
from app.infra.vectors import PineconeVectors  # noqa: E402

s = get_settings()
if not s.pinecone_api_key:
    sys.exit("PINECONE_API_KEY is not set.")
pv = PineconeVectors(s.pinecone_api_key, s.pinecone_index, s.pinecone_cloud, s.pinecone_region, s.pinecone_embed_model, s.pinecone_embed_dim)
print(f"seeded {seed_global(pv)} vectors into index '{s.pinecone_index}' (namespace _global)")
