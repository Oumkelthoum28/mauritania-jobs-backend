import os
from datetime import datetime, timedelta, timezone
import jwt
from bson import ObjectId
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from config.mongodb import db

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-secret-key-change-in-env")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24


def generate_jwt_token(user_id: str, role: str) -> str:
    payload = {
        "user_id": str(user_id),
        "role": role,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRATION_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def serialize_user(user_doc: dict) -> dict:
    return {
        "id": str(user_doc["_id"]),
        "full_name": user_doc.get("full_name", ""),
        "email": user_doc.get("email", ""),
        "phone": user_doc.get("phone", ""),
        "role": user_doc.get("role", ""),
        "is_active": user_doc.get("is_active", True),
        "created_at": user_doc.get("created_at"),
    }


class MongoUser:
    def __init__(self, user_doc: dict):
        self.id = str(user_doc["_id"])
        self.object_id = user_doc["_id"]
        self.full_name = user_doc.get("full_name", "")
        self.email = user_doc.get("email", "")
        self.phone = user_doc.get("phone", "")
        self.role = user_doc.get("role", "")
        self.is_active = user_doc.get("is_active", True)
        self.is_authenticated = True
        self.raw_doc = user_doc


class MongoJWTAuthentication(BaseAuthentication):
    def authenticate(self, request):
        auth_header = request.headers.get("Authorization")
        if not auth_header or not auth_header.startswith("Bearer "):
            return None

        token = auth_header.split(" ", 1)[1].strip()

        if db["blacklisted_tokens"].find_one({"token": token}):
            raise AuthenticationFailed("Session expired, please log in again.")

        try:
            payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        except jwt.ExpiredSignatureError:
            raise AuthenticationFailed("Token has expired.")
        except jwt.InvalidTokenError:
            raise AuthenticationFailed("Invalid token.")

        user_id = payload.get("user_id")
        if not user_id or not ObjectId.is_valid(user_id):
            raise AuthenticationFailed("Invalid user ID in token.")

        user_doc = db["users"].find_one({"_id": ObjectId(user_id)})
        if not user_doc:
            raise AuthenticationFailed("User not found.")

        if not user_doc.get("is_active", True):
            raise AuthenticationFailed("This account is disabled.")

        return (MongoUser(user_doc), token)