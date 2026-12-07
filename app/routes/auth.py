from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.rate_limit import rate_limit
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
)
from app.database import get_db
from app.models.user import User
from app.schemas.auth import TokenResponse, UserRegister, UserResponse
from app.schemas.engine import PasswordForgot, PasswordReset, RefreshRequest
from app.services.audit_service import audit
from app.services.auth_service import (
    authenticate_user,
    register_user,
    request_password_reset,
    reset_password,
)
from app.services.notification_service import flush_outbox

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"]
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("register", 10, 3600))]
)
def register(
    user_data: UserRegister,
    request: Request,
    db: Session = Depends(get_db)
):
    try:
        user = register_user(db, user_data)

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        ) from error

    except IntegrityError as error:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or phone number is already registered"
        ) from error

    audit(db, "auth.registered", user_id=user.id, request=request)
    db.commit()

    return user


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("login", 10, 60))]
)
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    user = authenticate_user(
        db,
        email=form_data.username,
        password=form_data.password
    )

    if not user:
        audit(db, "auth.login_failed", request=request)
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"}
        )

    audit(db, "auth.login", user_id=user.id, request=request)
    db.commit()

    return {
        "access_token": create_access_token(str(user.id)),
        "refresh_token": create_refresh_token(str(user.id)),
        "token_type": "bearer",
        "user": user
    }


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    data: RefreshRequest,
    db: Session = Depends(get_db)
):
    error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid refresh token"
    )

    try:
        payload = decode_refresh_token(data.refresh_token)
        user = db.get(User, UUID(payload["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError) as caught:
        raise error from caught

    if user is None or not user.is_active:
        raise error

    return {
        "access_token": create_access_token(str(user.id)),
        "refresh_token": create_refresh_token(str(user.id)),
        "token_type": "bearer",
        "user": user
    }


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("forgot", 5, 3600))]
)
def forgot_password(
    data: PasswordForgot,
    request: Request,
    db: Session = Depends(get_db)
):
    user = request_password_reset(db, data.email)

    if user is not None:
        audit(
            db, "auth.password_reset_requested",
            user_id=user.id, request=request
        )

    db.commit()
    flush_outbox(db)

    # Same answer whether or not the email exists.
    return {
        "message": "If that email is registered, a reset link has been sent."
    }


@router.post(
    "/reset-password",
    dependencies=[Depends(rate_limit("reset", 10, 3600))]
)
def reset_password_endpoint(
    data: PasswordReset,
    request: Request,
    db: Session = Depends(get_db)
):
    try:
        user = reset_password(db, data.token, data.new_password)
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error

    audit(db, "auth.password_reset", user_id=user.id, request=request)
    db.commit()

    return {"message": "Password updated. You can now sign in."}


@router.get("/me", response_model=UserResponse)
def get_me(
    current_user: User = Depends(get_current_user)
):
    return current_user
