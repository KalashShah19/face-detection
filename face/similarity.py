import numpy as np

from face import vector_store


def search(event_id: int, query_embedding, threshold: float) -> list[tuple[int, float]]:
    face_ids, embeddings = vector_store.load_vectors(event_id)
    if face_ids.shape[0] == 0:
        return []
    scores = embeddings @ query_embedding
    mask = scores >= threshold
    matched_ids = face_ids[mask]
    matched_scores = scores[mask]
    order = np.argsort(-matched_scores)
    return [(int(matched_ids[i]), float(matched_scores[i])) for i in order]
