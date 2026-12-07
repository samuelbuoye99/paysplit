from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.models.user import User
from app.schemas.kyc import (
    BVNFaceMatchRequest,
    BVNVerificationRequest,
    KYCResponse,
    NINVerificationRequest,
)
from app.services.bytid_client import BytidAPIError
from app.services.kyc_service import (
    create_liveness_session,
    get_or_create_kyc_record,
    retrieve_liveness_result,
    verify_bvn,
    verify_bvn_face_match,
    verify_nin,
)

router = APIRouter(
    prefix="/api/v1/kyc",
    tags=["KYC"]
)


@router.get("/me", response_model=KYCResponse)
def get_my_kyc(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_or_create_kyc_record(db, current_user)


@router.post("/nin/verify")
async def verify_my_nin(
    request: NINVerificationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        return await verify_nin(
            db=db,
            user=current_user,
            request=request
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        ) from error

    except BytidAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="NIN verification provider request failed"
        ) from error


@router.post("/bvn/verify")
async def verify_my_bvn(
    request: BVNVerificationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        return await verify_bvn(
            db=db,
            user=current_user,
            request=request
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        ) from error

    except BytidAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="BVN verification provider request failed"
        ) from error

@router.post("/liveness/session")
async def start_liveness_verification(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        return await create_liveness_session(
            db,
            current_user
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        ) from error

    except BytidAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Liveness session could not be created"
        ) from error

@router.get("/liveness/result")
async def get_liveness_verification_result(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        return await retrieve_liveness_result(
            db,
            current_user
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        ) from error

    except BytidAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not retrieve liveness result"
        ) from error


@router.post("/bvn/face-match")
async def bvn_face_match(
    request_data: BVNFaceMatchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        return await verify_bvn_face_match(
            db,
            current_user,
            request_data
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        ) from error

    except BytidAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="BVN face matching provider request failed"
        ) from error
