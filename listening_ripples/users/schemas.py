from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

class UserBase(BaseModel):
    """用户基础模型"""
    email: EmailStr
    name: Optional[str] = None
    phone_number: Optional[str] = None
    bio: Optional[str] = None

class UserCreate(UserBase):
    """用户创建模型"""
    password: str = Field(..., min_length=6, description="密码至少6位")

    @field_validator("password")
    @classmethod
    def password_length(cls, value: str) -> str:
        if len(value.encode()) > 72:
            raise ValueError("password_too_long")
        return value


class Registration(UserCreate):
    """Only the public API needs a code. Administrator provisioning uses UserCreate."""
    email_code: str = Field(pattern=r"^[0-9]{6}$", strict=True, repr=False)

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class UserUpdate(BaseModel):
    """用户更新模型"""
    name: Optional[str] = None
    phone_number: Optional[str] = None
    bio: Optional[str] = None
    model_config = ConfigDict(extra="forbid")


class AccountState(BaseModel):
    is_active: bool

class UserLogin(BaseModel):
    """用户登录模型"""
    email: EmailStr
    password: str
    code: str | None = Field(None, max_length=6)

class UserResponse(UserBase):
    """用户响应模型"""
    id: int
    is_active: bool
    login_count: int
    last_login_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class Token(BaseModel):
    """令牌模型"""
    access_token: str
    token_type: str
    user: UserResponse

class TokenData(BaseModel):
    """令牌数据模型"""
    email: Optional[str] = None