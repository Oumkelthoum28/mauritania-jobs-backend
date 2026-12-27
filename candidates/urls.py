from django.urls import path

from .views import CvView, FavoriteDetailView, FavoriteListView, ProfileView

urlpatterns = [
    path("profile/", ProfileView.as_view(), name="candidate-profile"),
    path("cv/", CvView.as_view(), name="candidate-cv"),
    path("favorites/", FavoriteListView.as_view(), name="favorite-list"),
    path("favorites/<str:favorite_id>/", FavoriteDetailView.as_view(), name="favorite-detail"),
]
