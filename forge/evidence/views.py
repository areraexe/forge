"""Evidence endpoints: attach, inspect, re-check, remove."""

from __future__ import annotations

from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from forge.common.exceptions import NotEligible
from forge.contributions.models import Contribution
from forge.projects.models import Project

from .models import Artefact
from .serializers import ArtefactSerializer, ArtefactWriteSerializer
from .services import add_artefact, may_attach_to, remove_artefact, verify_link


def _visible_artefacts(user):
    """
    Evidence inherits the visibility of whatever it is attached to.

    A draft project's artefacts are as private as the draft; a contribution's
    are visible to anyone who can see the project it belongs to, because that
    is who may be asked to confirm it.
    """
    visible_projects = Project.objects.visible_to(user).values("pk")
    return (
        Artefact.objects
        .filter(
            Q(project__in=visible_projects)
            | Q(contribution__contributor=user)
            | Q(contribution__project__in=visible_projects)
        )
        .select_related("added_by", "project", "contribution")
        .distinct()
    )


class ArtefactViewSet(mixins.RetrieveModelMixin,
                      mixins.DestroyModelMixin,
                      viewsets.GenericViewSet):
    """One piece of evidence: look at it, re-check it, remove it."""

    serializer_class = ArtefactSerializer
    permission_classes = [IsAuthenticated]
    # Never used at runtime -- get_queryset below replaces it. It is here so
    # that schema generation, which has no request to scope by, can still
    # work out that the path parameter is a UUID.
    queryset = Artefact.objects.none()
    # Declared here so that the re-check action may override it. DRF rejects
    # an @action keyword that is not already an attribute of the view.
    throttle_scope = "write"

    def get_queryset(self):
        return _visible_artefacts(self.request.user)

    def perform_destroy(self, instance):
        remove_artefact(instance, actor=self.request.user)

    @extend_schema(request=None, responses={200: ArtefactSerializer})
    @action(detail=True, methods=["post"], url_path="check-link",
            throttle_scope="expensive")
    def check_link_now(self, request, pk=None):
        """
        Open the link again and report what an outsider gets.

        Throttled as expensive work: it makes FORGE issue an outbound request
        on demand, and an unthrottled endpoint that does that is a way of
        using the platform to hammer somebody else's server.
        """
        artefact = self.get_object()
        if not artefact.is_link:
            return Response(
                {"detail": "That is an uploaded file, so there is no link to check."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        verify_link(artefact)
        return Response(self.get_serializer(artefact).data)


class _AttachView(APIView):
    """Shared body for the two attach endpoints."""

    permission_classes = [IsAuthenticated]
    # Multipart for uploads, JSON for links. Both go to the same handler.
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    throttle_scope = "write"

    def attach(self, request, *, project=None, contribution=None):
        serializer = ArtefactWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        artefact = add_artefact(
            actor=request.user, project=project, contribution=contribution,
            kind=data["kind"], title=data["title"],
            description=data.get("description", ""),
            url=data.get("url", ""), file=data.get("file"),
        )
        return Response(
            ArtefactSerializer(artefact, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class ProjectArtefactsView(_AttachView):
    """Evidence attached to a project: `/evidence/projects/<slug>/`."""

    def get_project(self, request, slug):
        return get_object_or_404(Project.objects.visible_to(request.user), slug=slug)

    @extend_schema(responses={200: ArtefactSerializer(many=True)})
    def get(self, request, slug=None):
        project = self.get_project(request, slug)
        return Response(ArtefactSerializer(
            project.artefacts.select_related("added_by").all(),
            many=True, context={"request": request},
        ).data)

    @extend_schema(request=ArtefactWriteSerializer, responses={201: ArtefactSerializer})
    def post(self, request, slug=None):
        return self.attach(request, project=self.get_project(request, slug))


class ContributionArtefactsView(_AttachView):
    """Evidence attached to a contribution: `/evidence/contributions/<pk>/`."""

    def get_contribution(self, request, pk):
        visible = Project.objects.visible_to(request.user).values("pk")
        return get_object_or_404(
            Contribution.objects.filter(
                Q(contributor=request.user) | Q(project__in=visible)
            ),
            pk=pk,
        )

    @extend_schema(responses={200: ArtefactSerializer(many=True)})
    def get(self, request, pk=None):
        contribution = self.get_contribution(request, pk)
        return Response(ArtefactSerializer(
            contribution.artefacts.select_related("added_by").all(),
            many=True, context={"request": request},
        ).data)

    @extend_schema(request=ArtefactWriteSerializer, responses={201: ArtefactSerializer})
    def post(self, request, pk=None):
        contribution = self.get_contribution(request, pk)
        if not may_attach_to(request.user, contribution=contribution):
            raise NotEligible(
                "Evidence for a contribution is added by the person claiming it. "
                "If you have something that supports somebody else's work, add it "
                "to the project instead.",
                code="not_your_contribution",
            )
        return self.attach(request, contribution=contribution)
