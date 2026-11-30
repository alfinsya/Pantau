from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

Role = Literal["owner", "analyst", "viewer"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    access_code: str = Field(min_length=20, max_length=200)


class Identity(BaseModel):
    subject: UUID
    display_name: str
    auth_mode: Literal["development", "account"] = "development"
    application_role: Literal["ADMIN", "USER"] = "USER"
    username: str | None = None
    email: str | None = None
    must_change_password: bool = False


class WorkspaceCreate(Input):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str):
        value = value.strip()
        if not value:
            raise ValueError("Nama ruang kerja wajib diisi.")
        return value


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    role: Role
    created_at: datetime


class MemberCreate(Input):
    subject: UUID
    role: Role


class MemberUpdate(Input):
    role: Role


class MemberOut(BaseModel):
    subject: UUID
    display_name: str
    role: Role
