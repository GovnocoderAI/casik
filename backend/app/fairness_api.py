"""Public verifier for revealed seed commitments."""

from fastapi import APIRouter, HTTPException, Query, Request

from backend.app.fairness import MAX_COUNTER, commitment, draw

router = APIRouter(prefix="/api/v1/fairness")


@router.get("/commitments/{seed_id}")
async def seed_proof(seed_id: str, request: Request):
    proof = await request.app.state.storage.fairness.proof(seed_id)
    if proof is None:
        raise HTTPException(404, "Unknown commitment")
    return {
        "id": proof.id, "commitment": proof.commitment,
        "client_seed": proof.client_seed if proof.server_seed else None,
        "next_nonce": str(proof.next_nonce) if proof.server_seed else None,
        "server_seed": proof.server_seed, "revealed_at": proof.revealed_at,
    }


@router.get("/commitments/{seed_id}/draw")
async def verify_draw(
    seed_id: str, request: Request,
    nonce: int = Query(ge=0, le=MAX_COUNTER), cursor: int = Query(default=0, ge=0, le=MAX_COUNTER),
):
    proof = await request.app.state.storage.fairness.proof(seed_id)
    if proof is None:
        raise HTTPException(404, "Unknown commitment")
    if proof.server_seed is None:
        raise HTTPException(409, "Seed has not been revealed")
    if nonce >= proof.next_nonce:
        raise HTTPException(404, "Unknown nonce")
    return {
        "commitment_matches": commitment(proof.server_seed) == proof.commitment,
        "value": draw(proof.server_seed, proof.client_seed, nonce, cursor),
        "denominator": 1 << 32,
    }
