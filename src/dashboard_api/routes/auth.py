"""Authentication route — POST /auth/login."""

import os

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from dashboard_api.auth import create_access_token

router = APIRouter()


@router.post("/auth/login")
def login(form: OAuth2PasswordRequestForm = Depends()):
    expected_user = os.environ.get("DASHBOARD_USERNAME", "admin")
    expected_pass = os.environ.get("DASHBOARD_PASSWORD", "")
    if not expected_pass:
        raise HTTPException(status_code=500, detail="DASHBOARD_PASSWORD not configured")
    if form.username != expected_user or form.password != expected_pass:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )
    token = create_access_token({"sub": form.username})
    return {"access_token": token, "token_type": "bearer"}
