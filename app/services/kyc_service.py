import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.kyc import KYC
from app.models.user import User
from app.schemas.kyc import (
    BVNFaceMatchRequest,
    BVNVerificationRequest,
    NINVerificationRequest,
)
from app.services.bytid_client import BytidAPIError
from app.services.mock_kyc_provider import get_kyc_client
from app.services.notification_service import flush_outbox, notify


def _notify_kyc(db, user, label: str, status: str, overall: str | None = None):
    if overall == "verified":
        notify(
            db, user, "kyc_verified", "Verification complete",
            "Your identity verification is complete. You can now receive "
            "and split your salary."
        )
    elif status == "verified":
        notify(
            db, user, "kyc_step_verified", f"{label} verified",
            f"Your {label} was verified successfully."
        )
    else:
        notify(
            db, user, "kyc_step_failed", f"{label} not verified",
            f"We could not verify your {label} (status: {status}). "
            "Please check your details and try again."
        )



def get_or_create_kyc_record(
    db: Session,
    user: User
) -> KYC:
    """
    Retrieve a user's KYC record or create an initial one.
    """

    record = db.scalar(
        select(KYC).where(KYC.user_id == user.id)
    )

    if record:
        return record

    record = KYC(user_id=user.id)

    try:
        db.add(record)
        db.commit()
        db.refresh(record)

    except IntegrityError:
        db.rollback()

        # Another request may have created the record
        # at the same time.
        record = db.scalar(
            select(KYC).where(KYC.user_id == user.id)
        )

        if record is None:
            raise

    return record


async def verify_nin(
    db: Session,
    user: User,
    request: NINVerificationRequest
) -> dict:
    """
    Verify a user's NIN through Bytid.
    Raw NIN data is never stored in the database.
    """

    record = get_or_create_kyc_record(db, user)

    if record.nin_status == "verified":
        raise ValueError("NIN has already been verified")

    if record.nin_status == "in_progress":
        raise ValueError(
            "A NIN verification is already in progress"
        )

    # Generate a unique reference for this verification.
    reference = f"paysplit-nin-{uuid.uuid4().hex}"

    # Save the reference and mark the check as in progress
    # before contacting the external provider.
    record.nin_status = "in_progress"
    record.nin_reference = reference
    record.provider = "bytid"

    db.commit()
    db.refresh(record)

    payload = {
        "id_number": request.nin,
        "first_name": request.first_name,
        "last_name": request.last_name,
        "dob": request.dob,
        "reference": reference
    }

    client = get_kyc_client()

    try:
        result = await client.request(
            "POST",
            "/identity/nin",
            json_data=payload
        )

    except BytidAPIError:
        # Leave the record in progress for investigation.
        # Do not automatically submit another paid request.
        raise

    provider_status = result.get("status")
    field_matches = result.get("field_matches") or {}

    all_fields_match = all(
        field_matches.get(field) is True
        for field in (
            "first_name",
            "last_name",
            "date_of_birth"
        )
    )

    if provider_status == "verified" and all_fields_match:
        record.nin_status = "verified"

    elif provider_status in ("failed", "not_found"):
        record.nin_status = "failed"

    else:
        record.nin_status = "requires_review"

    # Store only the provider reference, never the raw NIN.
    record.nin_reference = result.get("reference") or reference

    _notify_kyc(db, user, "NIN", record.nin_status)
    db.commit()
    flush_outbox(db)
    db.refresh(record)

    return {
        "nin_status": record.nin_status,
        "verification_reference": record.nin_reference,
        "masked_nin": result.get("id_number"),
        "field_matches": field_matches
    }


async def verify_bvn(
    db: Session,
    user: User,
    request: BVNVerificationRequest
) -> dict:
    """
    Verify a user's BVN through Bytid.
    Raw BVN data is never stored in the database.
    """

    record = get_or_create_kyc_record(db, user)

    if record.bvn_status == "verified":
        raise ValueError("BVN has already been verified")

    if record.bvn_status == "in_progress":
        raise ValueError(
            "A BVN verification is already in progress"
        )

    reference = f"paysplit-bvn-{uuid.uuid4().hex}"

    record.bvn_status = "in_progress"
    record.bvn_reference = reference
    record.provider = "bytid"

    db.commit()
    db.refresh(record)

    payload = {
        "id_number": request.bvn,
        "first_name": request.first_name,
        "last_name": request.last_name,
        "dob": request.dob,
        "reference": reference
    }

    client = get_kyc_client()

    try:
        result = await client.request(
            "POST",
            "/identity/bvn",
            json_data=payload
        )

    except BytidAPIError:
        raise

    provider_status = result.get("status")
    field_matches = result.get("field_matches") or {}

    all_fields_match = all(
        field_matches.get(field) is True
        for field in (
            "first_name",
            "last_name",
            "date_of_birth"
        )
    )

    if provider_status == "verified" and all_fields_match:
        record.bvn_status = "verified"

    elif provider_status in ("failed", "not_found"):
        record.bvn_status = "failed"

    else:
        record.bvn_status = "requires_review"

    record.bvn_reference = result.get("reference") or reference

    _notify_kyc(db, user, "BVN", record.bvn_status)
    db.commit()
    flush_outbox(db)
    db.refresh(record)

    return {
        "bvn_status": record.bvn_status,
        "verification_reference": record.bvn_reference,
        "masked_bvn": result.get("id_number"),
        "field_matches": field_matches
    }


async def verify_bvn_face_match(
    db: Session,
    user: User,
    request_data: BVNFaceMatchRequest
) -> dict:

    record = get_or_create_kyc_record(db, user)

    if record.bvn_status != "verified":
        raise ValueError(
            "BVN must be verified before face matching"
        )

    if record.liveness_status != "verified":
        raise ValueError(
            "A passed liveness session is required"
        )

    if not record.liveness_reference:
        raise ValueError(
            "No liveness session is available"
        )

    if record.face_match_status == "verified":
        raise ValueError(
            "BVN face matching has already been completed"
        )

    if record.face_match_status == "in_progress":
        raise ValueError(
            "BVN face matching is already in progress"
        )

    reference = f"paysplit-face-{uuid.uuid4().hex}"

    record.face_match_status = "in_progress"
    record.face_match_reference = reference
    db.commit()

    payload = {
        "id_number": request_data.bvn,
        "first_name": request_data.first_name,
        "last_name": request_data.last_name,
        "dob": request_data.dob,
        "liveness_session_id": record.liveness_reference,
        "reference": reference
    }

    client = get_kyc_client()

    try:
        result = await client.request(
            "POST",
            "/identity/bvn/face-match",
            json_data=payload
        )
    except BytidAPIError:
        # Keep the operation in progress until its
        # provider result can be investigated.
        raise

    face_match = result.get("face_match") or {}
    field_matches = result.get("field_matches") or {}

    match_status = face_match.get("status")
    verification_status = result.get("status")

    all_fields_match = all(
        field_matches.get(field) is True
        for field in (
            "first_name",
            "last_name",
            "date_of_birth"
        )
    )

    if (
        verification_status == "verified"
        and match_status == "matched"
        and all_fields_match
    ):
        record.face_match_status = "verified"

    elif match_status == "unavailable":
        record.face_match_status = "requires_review"

    else:
        record.face_match_status = "failed"

    # Only approve overall KYC when every required
    # verification has passed.
    if (
        record.nin_status == "verified"
        and record.bvn_status == "verified"
        and record.liveness_status == "verified"
        and record.face_match_status == "verified"
    ):
        record.overall_status = "verified"
    else:
        record.overall_status = "pending"

    _notify_kyc(
        db, user, "face match", record.face_match_status,
        overall=record.overall_status
    )
    db.commit()
    flush_outbox(db)
    db.refresh(record)

    return {
        "face_match_status": record.face_match_status,
        "overall_status": record.overall_status,
        "verification_reference": reference,
        "provider_face_match_status": match_status,
        "face_match_score": face_match.get("score"),
        "field_matches": field_matches
    }


async def create_liveness_session(
    db: Session,
    user: User
) -> dict:
    """
    Create a hosted Bytid liveness session for a user.
    """

    record = get_or_create_kyc_record(db, user)

    if record.face_match_status == "verified":
        raise ValueError(
            "Face matching has already been completed"
        )

    if record.face_match_status == "in_progress":
        raise ValueError(
            "A face match is already in progress"
        )

    if record.liveness_status == "in_progress":
        raise ValueError(
            "A liveness session is already in progress"
        )

    reference = f"paysplit-live-{uuid.uuid4().hex}"

    client = get_kyc_client()

    result = await client.request(
        "POST",
        "/liveness/sessions",
        json_data={"reference": reference}
    )

    session_id = result.get("id")
    verification_url = result.get("url")

    if not session_id or not verification_url:
        raise BytidAPIError(
            "Bytid did not return a valid liveness session"
        )

    record.liveness_status = "in_progress"
    record.liveness_reference = session_id
    record.provider = "bytid"

    db.commit()
    db.refresh(record)

    return {
        "liveness_status": record.liveness_status,
        "session_id": session_id,
        "verification_url": verification_url,
        "expires_at": result.get("expires_at")
    }


async def retrieve_liveness_result(
    db: Session,
    user: User
) -> dict:
    """
    Retrieve a user's Bytid liveness result and update KYC.
    """

    record = get_or_create_kyc_record(db, user)

    if not record.liveness_reference:
        raise ValueError("No liveness session found")

    client = get_kyc_client()

    result = await client.request(
        "GET",
        f"/liveness/sessions/{record.liveness_reference}"
    )

    provider_status = result.get("status")

    if (
        provider_status == "passed"
        and result.get("live") is True
        and result.get("usable_for_face_match") is True
    ):
        record.liveness_status = "verified"

    elif provider_status in ("failed", "expired"):
        record.liveness_status = "failed"

    else:
        record.liveness_status = "in_progress"

    # Overall KYC remains pending until face matching
    # and all required identity checks are completed.
    # Never downgrade a fully verified user.
    if record.overall_status != "verified":
        record.overall_status = "pending"

    db.commit()
    db.refresh(record)

    return {
        "liveness_status": record.liveness_status,
        "overall_status": record.overall_status,
        "session_id": record.liveness_reference,
        "live": result.get("live"),
        "score": result.get("score"),
        "usable_for_face_match": result.get(
            "usable_for_face_match"
        )
    }
