from datetime import datetime, timezone
from django.contrib.auth.hashers import make_password, check_password
from pymongo.errors import DuplicateKeyError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.mongodb import db
from .auth_utils import generate_jwt_token, serialize_user
from .permissions import IsAuthenticatedMongo

ALLOWED_ROLES = {"candidat", "entreprise", "organisme", "administrateur"}


class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data
        full_name = str(data.get("full_name", "")).strip()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        phone = str(data.get("phone", "")).strip()
        role = str(data.get("role", "candidat")).strip().lower()

        if not full_name or not email or not password:
            return Response(
                {"error": "Full name, email, and password are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(password) < 6:
            return Response(
                {"error": "Password must be at least 6 characters long."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if role not in ALLOWED_ROLES:
            return Response(
                {"error": f"Invalid role. Allowed roles: {', '.join(ALLOWED_ROLES)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = datetime.now(timezone.utc)
        user_doc = {
            "full_name": full_name,
            "email": email,
            "password_hash": make_password(password),
            "phone": phone,
            "role": role,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }

        try:
            result = db["users"].insert_one(user_doc)
            user_doc["_id"] = result.inserted_id
        except DuplicateKeyError:
            return Response(
                {"error": "This email is already registered."},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(
            {
                "message": "Account created successfully.",
                "user": serialize_user(user_doc),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        email = str(request.data.get("email", "")).strip().lower()
        password = str(request.data.get("password", ""))

        if not email or not password:
            return Response(
                {"error": "Email and password are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_doc = db["users"].find_one({"email": email})
        if not user_doc or not check_password(password, user_doc.get("password_hash", "")):
            return Response(
                {"error": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user_doc.get("is_active", True):
            return Response(
                {"error": "This account is disabled."},
                status=status.HTTP_403_FORBIDDEN,
            )

        token = generate_jwt_token(str(user_doc["_id"]), user_doc["role"])

        return Response(
            {
                "message": "Login successful.",
                "token": token,
                "user": serialize_user(user_doc),
            },
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticatedMongo]

    def post(self, request):
        token = request.auth
        if token:
            db["blacklisted_tokens"].insert_one({
                "token": token,
                "created_at": datetime.now(timezone.utc),
            })
        return Response({"message": "Logout successful."}, status=status.HTTP_200_OK)


class MeView(APIView):
    permission_classes = [IsAuthenticatedMongo]

    def get(self, request):
        return Response(
            {"user": serialize_user(request.user.raw_doc)},
            status=status.HTTP_200_OK,
        )