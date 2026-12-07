from fastapi import HTTPException, status


def get_owned_or_404(db, model, object_id, user, label: str):
    """Fetch a row only if it belongs to the user. Other users' rows look
    exactly like missing rows (404), so IDs cannot be probed."""
    item = db.get(model, object_id)

    if item is None or item.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} not found"
        )

    return item
