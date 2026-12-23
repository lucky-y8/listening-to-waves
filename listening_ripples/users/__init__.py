from .schemas import UserCreate, UserLogin, UserResponse, Token
from .crud import UserCRUD
from .security import create_access_token, verify_password, get_password_hash
from .dependencies import get_current_user, get_current_active_user

def __getattr__(name):
    if name == "router":
        from .api import router
        return router
    raise AttributeError(name)


__all__ = [
    "router",
    "UserCreate",
    "UserLogin",
    "UserResponse",
    "Token",
    "UserCRUD",
    "create_access_token",
    "verify_password",
    "get_password_hash",
    "get_current_user",
    "get_current_active_user"
]