from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import ArtefactViewSet, ContributionArtefactsView, ProjectArtefactsView

router = DefaultRouter()
router.register("artefacts", ArtefactViewSet, basename="artefact")

urlpatterns = [
    path("projects/<slug:slug>/", ProjectArtefactsView.as_view(),
         name="project-artefacts"),
    path("contributions/<uuid:pk>/", ContributionArtefactsView.as_view(),
         name="contribution-artefacts"),
    path("", include(router.urls)),
]
