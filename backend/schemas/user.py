"""User profile and account deletion schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class UpdateProfileRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)

    @field_validator("full_name")
    @classmethod
    def clean_full_name(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)
