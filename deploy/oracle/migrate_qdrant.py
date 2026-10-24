"""Copies one collection from Qdrant Cloud into an environment's local Qdrant:
every point with its vector and payload, under the same id, so stored
citations and chunk ids keep working. Safe to run again: points are upserted
by id, and the counts are compared at the end.

Runs inside the environment's API container, which has qdrant-client and can
reach the local Qdrant by its service name:
  docker cp migrate_qdrant.py citely-dev-api-1:/tmp/
  docker exec -e SRC_URL=... -e SRC_API_KEY=... -e COLLECTION=... \
    citely-dev-api-1 python /tmp/migrate_qdrant.py
"""
import os
import sys

from qdrant_client import QdrantClient, models

source = QdrantClient(url=os.environ["SRC_URL"], api_key=os.environ["SRC_API_KEY"], timeout=120)
target = QdrantClient(url=os.environ.get("DST_URL", "http://qdrant:6333"), timeout=120)
name = os.environ["COLLECTION"]

info = source.get_collection(name)
if not target.collection_exists(name):
    target.create_collection(name, vectors_config=info.config.params.vectors)
# The same payload indexes (document_id, owner_id, ...): Qdrant refuses filtered
# searches without them, and the API's queries always filter.
for field, index in (info.payload_schema or {}).items():
    target.create_payload_index(name, field, field_schema=index.data_type, wait=True)

copied, offset = 0, None
while True:
    points, offset = source.scroll(name, limit=256, offset=offset, with_payload=True, with_vectors=True)
    if points:
        target.upsert(
            name,
            points=[models.PointStruct(id=p.id, vector=p.vector, payload=p.payload) for p in points],
            wait=True,
        )
        copied += len(points)
        print(f"  {copied} points copied", flush=True)
    if offset is None:
        break

in_source = source.count(name, exact=True).count
in_target = target.count(name, exact=True).count
print(f"{name}: {in_source} points in Qdrant Cloud, {in_target} here")
sys.exit(0 if in_source == in_target else 1)
