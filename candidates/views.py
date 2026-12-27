from datetime import date, datetime, timezone
from uuid import uuid4

from bson import ObjectId
from django.conf import settings
from pymongo.errors import DuplicateKeyError
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from config.mongodb import db
from users.permissions import IsCandidate

# Un seul profil par utilisateur, un seul favori par couple candidat/offre
db["candidates"].create_index("user_id", unique=True)
db["favorites"].create_index([("candidate_id", 1), ("offer_id", 1)], unique=True)

TEXT_FIELDS = ("date_of_birth", "address")
LIST_FIELDS = ("education", "skills", "experiences")
MAX_CV_SIZE = 5 * 1024 * 1024  # 5 Mo


def error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


def read_fields(data):
    """Retourne (champs valides, message d'erreur)."""
    if not isinstance(data, dict):
        return None, "A JSON object is expected."

    fields = {}
    for name in TEXT_FIELDS:
        if name in data:
            fields[name] = str(data[name] or "").strip()

    for name in LIST_FIELDS:
        if name in data:
            if not isinstance(data[name], list):
                return None, f"{name} must be a list."
            fields[name] = data[name]

    if fields.get("date_of_birth"):
        try:
            date.fromisoformat(fields["date_of_birth"])
        except ValueError:
            return None, "date_of_birth must use the format YYYY-MM-DD."

    return fields, None


def serialize_candidate(doc):
    return {
        "id": str(doc["_id"]),
        "user_id": str(doc["user_id"]),
        "cv_url": doc.get("cv_url", ""),
        **{name: doc.get(name, "") for name in TEXT_FIELDS},
        **{name: doc.get(name, []) for name in LIST_FIELDS},
    }


def serialize_favorite(doc):
    return {
        "id": str(doc["_id"]),
        "candidate_id": str(doc["candidate_id"]),
        "offer_id": str(doc["offer_id"]),
        "created_at": doc.get("created_at"),
    }


def get_candidate(user):
    return db["candidates"].find_one({"user_id": user.object_id})


class ProfileView(APIView):
    permission_classes = [IsCandidate]

    def get(self, request):
        candidate = get_candidate(request.user)
        if not candidate:
            return error("Candidate profile not found.", status.HTTP_404_NOT_FOUND)
        return Response({"candidate": serialize_candidate(candidate)})

    def put(self, request):
        """Crée le profil s'il n'existe pas, sinon le modifie."""
        fields, message = read_fields(request.data)
        if message:
            return error(message)

        now = datetime.now(timezone.utc)
        candidate = get_candidate(request.user)

        if candidate:
            fields["updated_at"] = now
            db["candidates"].update_one({"_id": candidate["_id"]}, {"$set": fields})
            candidate.update(fields)
            return Response({"candidate": serialize_candidate(candidate)})

        doc = {name: "" for name in TEXT_FIELDS}
        doc.update({name: [] for name in LIST_FIELDS})
        doc.update(fields)
        doc.update({"user_id": request.user.object_id, "cv_url": "",
                    "created_at": now, "updated_at": now})
        try:
            doc["_id"] = db["candidates"].insert_one(doc).inserted_id
        except DuplicateKeyError:
            return error("Profile already exists.", status.HTTP_409_CONFLICT)

        return Response({"candidate": serialize_candidate(doc)}, status=status.HTTP_201_CREATED)


class CvView(APIView):
    permission_classes = [IsCandidate]
    parser_classes = [MultiPartParser]

    def post(self, request):
        candidate = get_candidate(request.user)
        if not candidate:
            return error("Create your candidate profile first.", status.HTTP_404_NOT_FOUND)

        cv = request.FILES.get("cv")
        if not cv:
            return error("Send the file in the 'cv' field.")
        if cv.size > MAX_CV_SIZE:
            return error("The CV must not exceed 5 MB.")

        # On vérifie l'extension et le début du fichier
        header = cv.read(5)
        cv.seek(0)
        if not cv.name.lower().endswith(".pdf") or header != b"%PDF-":
            return error("Only PDF files are accepted.")

        folder = settings.BASE_DIR / "media" / "cvs"
        folder.mkdir(parents=True, exist_ok=True)
        filename = f"{candidate['_id']}_{uuid4().hex}.pdf"
        with open(folder / filename, "wb") as target:
            for chunk in cv.chunks():
                target.write(chunk)

        cv_url = f"media/cvs/{filename}"
        db["candidates"].update_one(
            {"_id": candidate["_id"]},
            {"$set": {"cv_url": cv_url, "updated_at": datetime.now(timezone.utc)}},
        )

        old = candidate.get("cv_url")
        if old:
            (settings.BASE_DIR / old).unlink(missing_ok=True)

        return Response({"cv_url": cv_url}, status=status.HTTP_201_CREATED)


class FavoriteListView(APIView):
    permission_classes = [IsCandidate]

    def get(self, request):
        candidate = get_candidate(request.user)
        if not candidate:
            return error("Create your candidate profile first.", status.HTTP_404_NOT_FOUND)
        docs = db["favorites"].find({"candidate_id": candidate["_id"]})
        return Response({"favorites": [serialize_favorite(d) for d in docs]})

    def post(self, request):
        candidate = get_candidate(request.user)
        if not candidate:
            return error("Create your candidate profile first.", status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        offer_id = str(data.get("offer_id", ""))
        if not ObjectId.is_valid(offer_id):
            return error("A valid offer_id is required.")

        # A ajouter quand l'étudiant 4 aura fini : vérifier que l'offre existe
        doc = {
            "candidate_id": candidate["_id"],
            "offer_id": ObjectId(offer_id),
            "created_at": datetime.now(timezone.utc),
        }
        try:
            doc["_id"] = db["favorites"].insert_one(doc).inserted_id
        except DuplicateKeyError:
            return error("Offer already in favorites.", status.HTTP_409_CONFLICT)

        return Response({"favorite": serialize_favorite(doc)}, status=status.HTTP_201_CREATED)


class FavoriteDetailView(APIView):
    permission_classes = [IsCandidate]

    def delete(self, request, favorite_id):
        candidate = get_candidate(request.user)
        if not candidate or not ObjectId.is_valid(favorite_id):
            return error("Favorite not found.", status.HTTP_404_NOT_FOUND)

        result = db["favorites"].delete_one(
            {"_id": ObjectId(favorite_id), "candidate_id": candidate["_id"]}
        )
        if not result.deleted_count:
            return error("Favorite not found.", status.HTTP_404_NOT_FOUND)

        return Response({"message": "Favorite removed."})
