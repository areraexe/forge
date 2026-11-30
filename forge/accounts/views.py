"""Account and reference-data endpoints."""

from __future__ import annotations

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from forge.common.exceptions import DomainRuleViolation
from forge.common.permissions import HasPlatformRole, IsVerifiedStudent
from forge.common.throttling import LoginEmailThrottle, LoginRateThrottle
from forge.projects.serializers import RoleSuggestionSerializer
from forge.projects.services import suggest_roles_for

from .models import (
    DisciplineArea,
    EmailVerification,
    Invitation,
    PasswordSetup,
    Programme,
    RoleGrant,
    School,
    Skill,
    User,
    UserSkill,
)
from .serializers import (
    AcceptInvitationSerializer,
    ChangePasswordSerializer,
    CreateInvitationSerializer,
    DisciplineAreaSerializer,
    EmailLogSerializer,
    ForgeTokenObtainPairSerializer,
    GrantRoleSerializer,
    InvitationPreviewSerializer,
    InvitationSerializer,
    MemberSerializer,
    MeSerializer,
    PasswordSetupPreviewSerializer,
    PasswordSetupSerializer,
    ProgrammeSerializer,
    PublicUserSerializer,
    RegistrationSerializer,
    ResendVerificationSerializer,
    RoleGrantSerializer,
    SchoolSerializer,
    SetRecoveryEmailSerializer,
    SkillSerializer,
    UserSkillSerializer,
    VerifyEmailSerializer,
)
from .services import (
    accept_invitation,
    cancel_recovery_email,
    complete_password_setup,
    erase_user,
    export_personal_data,
    grant_role,
    invite,
    peek_invitation,
    peek_password_setup,
    register_student,
    request_recovery_email,
    resend_invitation,
    revoke_invitation,
    revoke_role,
    send_password_setup,
    send_verification_email,
    suggest_public_slug,
    verify_email,
)


def session_for(user) -> dict:
    """
    The payload that signs somebody in.

    Setting a password and accepting an invitation both end with the member
    holding a working account and no reason to be sent back to a sign-in form
    to type the password they chose ten seconds ago. Both return this.
    """
    from rest_framework_simplejwt.tokens import RefreshToken

    refresh = RefreshToken.for_user(user)
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
        "member": MeSerializer(user).data,
    }


class ForgeTokenObtainPairView(TokenObtainPairView):
    """
    Sign-in.

    Two throttles and a lockout, for three different attacks. The address
    throttle stops one host working through a list of accounts; the email
    throttle stops a botnet working on one account; the lockout stops a slow
    grind that stays under both. See forge/common/throttling.py.
    """

    serializer_class = ForgeTokenObtainPairSerializer
    throttle_classes = [LoginRateThrottle, LoginEmailThrottle]


class RegistrationView(APIView):
    """
    Join FORGE with a University email address.

    The response is identical whether or not the address already has an
    account. That is not politeness: a different answer turns this endpoint
    into a way of discovering which students are registered, which is exactly
    the enumeration the credential-by-email design is meant to prevent.
    """

    permission_classes = [AllowAny]
    throttle_scope = "registration"

    SENT = {
        "detail": (
            "If that is a valid University address, a link for choosing your "
            "password is on its way to it. Check your inbox, and your spam "
            "folder."
        ),
    }

    @extend_schema(request=RegistrationSerializer, responses={202: None})
    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        programme = data.get("programme")

        try:
            register_student(
                email=data["email"],
                full_name=data["full_name"],
                programme=programme,
                school=programme.school if programme else None,
                year_of_study=data.get("year_of_study"),
                recovery_email=data.get("recovery_email", ""),
                public_slug=data.get("public_slug") or "",
            )
        except DomainRuleViolation as error:
            # An address that is already taken gets the same answer as a new
            # one. Anything else is an honest failure the caller should see.
            if error.code != "email_taken":
                raise

        return Response(self.SENT, status=status.HTTP_202_ACCEPTED)


class PasswordSetupView(APIView):
    """
    Choose a password from a link.

    GET describes the link without spending it, so the screen can say whose
    account this is before asking for anything. POST sets the password and
    returns a session, because a member who has just proved their mailbox and
    chosen a password has nothing left to prove at a sign-in form.

    Throttled as a sign-in rather than as a registration: the token is a
    credential, and an unthrottled endpoint that accepts one is somewhere to
    guess at them.
    """

    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        parameters=[OpenApiParameter("token", str, required=True)],
        responses={200: PasswordSetupPreviewSerializer},
    )
    def get(self, request):
        setup = peek_password_setup(request.query_params.get("token", ""))
        return Response(PasswordSetupPreviewSerializer({
            "email": setup.user.email,
            "full_name": setup.user.full_name,
            "reason": setup.reason,
            "expires_at": setup.expires_at,
        }).data)

    @extend_schema(request=PasswordSetupSerializer, responses={200: None})
    def post(self, request):
        serializer = PasswordSetupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = complete_password_setup(
            token=serializer.validated_data["token"],
            password=serializer.validated_data["password"],
        )
        return Response(session_for(user))


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "email-verification"

    @extend_schema(request=VerifyEmailSerializer, responses={200: None})
    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, already = verify_email(serializer.validated_data["token"])

        # `purpose` lets the client offer the right remedy when something goes
        # wrong later: a recovery-address link and a registration link have
        # completely different next steps.
        purpose = (
            "recovery_email"
            if user.recovery_email and not user.pending_recovery_email
            else "registration"
        )
        return Response({
            "already_confirmed": already,
            "purpose": purpose,
            "confirmed_address": user.recovery_email or user.email,
            "member": MeSerializer(user).data,
        })


class ResendVerificationView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "email-verification"

    @extend_schema(request=ResendVerificationSerializer, responses={202: None})
    def post(self, request):
        serializer = ResendVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email=serializer.validated_data["email"].lower()).first()
        if user and not user.has_usable_password():
            # The account never got past its setup link — the first one has
            # expired, or never arrived. Send another rather than a
            # confirmation link, which would verify the address and still
            # leave them with no way to sign in.
            _, token = PasswordSetup.issue(user)
            send_password_setup(user, token)
        elif user and user.email_verified_at is None:
            verification, token = EmailVerification.issue(user, user.email)
            send_verification_email(user, token, verification.purpose)
        # The same response either way: whether an address is registered is not
        # something an unauthenticated caller gets to find out.
        return Response(
            {"detail": "If that address has a FORGE account still waiting to be "
                       "set up, a new link is on its way to it."},
            status=status.HTTP_202_ACCEPTED,
        )


class SlugAvailabilityView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        parameters=[OpenApiParameter("slug", str, required=True),
                    OpenApiParameter("name", str, required=False)],
        responses={200: None},
    )
    def get(self, request):
        from .models import RESERVED_SLUGS

        slug = (request.query_params.get("slug") or "").lower().strip()
        if not slug:
            return Response({"suggestion": suggest_public_slug(
                request.query_params.get("name", "") or "member")})
        taken = slug in RESERVED_SLUGS or User.objects.filter(public_slug=slug).exists()
        return Response({
            "slug": slug,
            "available": not taken,
            "suggestion": None if not taken else suggest_public_slug(slug),
        })


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: MeSerializer})
    def get(self, request):
        return Response(MeSerializer(request.user).data)

    @extend_schema(request=MeSerializer, responses={200: MeSerializer})
    def patch(self, request):
        serializer = MeSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class RecoveryEmailView(APIView):
    """
    Add, replace or withdraw the personal address on an account.

    POST starts confirmation of a new address; DELETE abandons a pending one.
    The address is not promoted to `recovery_email` until the link is followed,
    and `pending_recovery_email` is what the interface shows in the meantime --
    without it, submitting the form appeared to do nothing at all.
    """

    permission_classes = [IsAuthenticated]
    throttle_scope = "email-verification"

    @extend_schema(request=SetRecoveryEmailSerializer, responses={202: MeSerializer})
    def post(self, request):
        serializer = SetRecoveryEmailSerializer(data=request.data,
                                                context={"request": request})
        serializer.is_valid(raise_exception=True)
        address = serializer.validated_data["recovery_email"]
        delivered = request_recovery_email(request.user, address)
        request.user.refresh_from_db()

        return Response(
            {
                "member": MeSerializer(request.user).data,
                "delivered": delivered,
                "detail": (
                    f"Confirm the address by following the link we sent to {address}."
                    if delivered else
                    f"We could not send to {address} just now. The address is saved "
                    f"as pending -- try sending the link again in a moment."
                ),
            },
            status=status.HTTP_202_ACCEPTED,
        )

    @extend_schema(responses={200: MeSerializer})
    def delete(self, request):
        cancel_recovery_email(request.user)
        request.user.refresh_from_db()
        return Response(MeSerializer(request.user).data)


class ResendRecoveryEmailView(APIView):
    """Send the confirmation link again for an address already pending."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "email-verification"

    @extend_schema(request=None, responses={202: None})
    def post(self, request):
        address = request.user.pending_recovery_email
        if not address:
            raise DomainRuleViolation("There is no address waiting to be confirmed.")
        delivered = request_recovery_email(request.user, address)
        return Response(
            {"delivered": delivered,
             "detail": f"Sent again to {address}." if delivered
                       else "We could not send it just now. Try again shortly."},
            status=status.HTTP_202_ACCEPTED,
        )


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "auth"

    @extend_schema(request=ChangePasswordSerializer, responses={200: None})
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data,
                                              context={"request": request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        # Choosing a password retires the generated one, so the member is no
        # longer held at the change-password screen.
        request.user.must_change_password = False
        request.user.save(update_fields=["password", "must_change_password",
                                         "updated_at"])

        from forge.audit.models import AuditEvent
        from forge.audit.services import record as audit

        audit(AuditEvent.Action.PASSWORD_CHANGED, actor=request.user,
              target=request.user)
        return Response({"detail": "Password changed.",
                         "member": MeSerializer(request.user).data})


class MyDataView(APIView):
    """
    Data subject rights, Data Protection Act 2019.

    GET returns everything the platform holds about the caller. DELETE erases
    their personal data while leaving other members' confirmed records intact
    -- see accounts.services.erase_user for why that boundary is where it is.
    """

    permission_classes = [IsAuthenticated]
    throttle_scope = "export"

    @extend_schema(responses={200: None})
    def get(self, request):
        return Response(export_personal_data(request.user))

    @extend_schema(responses={200: None})
    def delete(self, request):
        confirmation = request.data.get("confirm_slug") if hasattr(request, "data") else None
        if confirmation != request.user.public_slug:
            return Response(
                {"error": {
                    "code": "confirmation_required",
                    "detail": "Send {\"confirm_slug\": \"<your public slug>\"} to "
                              "confirm. Erasure cannot be undone.",
                }},
                status=status.HTTP_400_BAD_REQUEST,
            )
        erase_user(request.user, requested_by=request.user)
        return Response({"detail": "Your personal data has been erased and your "
                                   "account closed."})


class MySkillsViewSet(viewsets.ModelViewSet):
    queryset = UserSkill.objects.none()  # real filtering happens in get_queryset
    serializer_class = UserSkillSerializer
    permission_classes = [IsVerifiedStudent]

    def get_queryset(self):
        return UserSkill.objects.filter(user=self.request.user).select_related("skill")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class MemberViewSet(mixins.RetrieveModelMixin, mixins.ListModelMixin,
                    viewsets.GenericViewSet):
    """Browsing members. Read-only, and email addresses never appear."""
    queryset = User.objects.none()  # real filtering happens in get_queryset

    permission_classes = [IsAuthenticated]
    lookup_field = "public_slug"
    search_fields = ["full_name", "preferred_name", "headline", "public_slug"]
    filterset_fields = ["school", "programme", "kind"]

    def get_queryset(self):
        return (
            User.objects.filter(is_active=True)
            .exclude(status__in=[User.Status.CLOSED, User.Status.PENDING])
            .select_related("school", "programme")
            .prefetch_related("skills__skill", "interests")
        )

    def get_serializer_class(self):
        return MemberSerializer if self.action == "retrieve" else PublicUserSerializer

    @extend_schema(responses={200: RoleSuggestionSerializer(many=True)})
    @action(detail=False, methods=["get"], url_path="suggested-roles")
    def suggested_roles(self, request):
        """
        Open roles that fit the caller.

        The most common way a voluntary platform dies is that a willing
        student cannot find the thing they would gladly have done.
        """
        roles = suggest_roles_for(request.user, limit=12)
        return Response(RoleSuggestionSerializer(roles, many=True,
                                                 context={"request": request}).data)


class RoleGrantViewSet(viewsets.ModelViewSet):
    """Granting and revoking standing roles. Stewards only."""
    queryset = RoleGrant.objects.none()  # real filtering happens in get_queryset

    serializer_class = RoleGrantSerializer
    permission_classes = [HasPlatformRole]
    required_roles = [RoleGrant.Role.FACULTY_ADVISOR, RoleGrant.Role.PLATFORM_MAINTAINER]
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        return (RoleGrant.objects.select_related("user", "granted_by", "discipline_area")
                .order_by("-granted_at"))

    @extend_schema(request=GrantRoleSerializer, responses={201: RoleGrantSerializer})
    def create(self, request, *args, **kwargs):
        serializer = GrantRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = grant_role(granted_by=request.user, **serializer.validated_data)
        return Response(RoleGrantSerializer(grant).data, status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        grant = self.get_object()
        revoke_role(grant=grant, revoked_by=request.user,
                    note=request.query_params.get("note", ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReferenceDataView(APIView):
    """
    Everything a client needs to render its forms, in one call.

    Deliberately one request rather than five. Most members are on a phone and
    on a constrained connection, and five round trips before a registration
    form can be drawn is four too many.
    """

    permission_classes = [AllowAny]

    @extend_schema(responses={200: None})
    def get(self, request):
        from django.conf import settings

        return Response({
            # How to sign in, so the client can offer University single
            # sign-on when it exists and say nothing about it when it does
            # not. A button that only pretends to work is worse than no
            # button -- somebody will press it and conclude the site is broken.
            "identity": {
                "oidc_enabled": settings.OIDC_ENABLED,
                "university_email_domains": settings.UNIVERSITY_EMAIL_DOMAINS,
                "password_by_setup_link": settings.FORGE_POLICY["PASSWORD_BY_SETUP_LINK"],
            },
            "schools": SchoolSerializer(
                School.objects.filter(is_active=True), many=True).data,
            "programmes": ProgrammeSerializer(
                Programme.objects.filter(is_active=True).select_related("school"),
                many=True).data,
            "discipline_areas": DisciplineAreaSerializer(
                DisciplineArea.objects.filter(is_active=True), many=True).data,
            "skills": SkillSerializer(
                Skill.objects.filter(is_approved=True)[:300], many=True).data,
        })


class SkillViewSet(mixins.ListModelMixin, mixins.CreateModelMixin,
                   viewsets.GenericViewSet):
    """
    The shared skill vocabulary.

    Members may propose a skill; it becomes visible in the shared list only
    once a moderator approves it. Otherwise the tag cloud is unusable for
    role matching within a trimester.
    """
    queryset = Skill.objects.none()  # real filtering happens in get_queryset

    serializer_class = SkillSerializer
    permission_classes = [IsVerifiedStudent]
    search_fields = ["name"]

    def get_queryset(self):
        queryset = Skill.objects.all()
        if self.request.query_params.get("include_proposed") != "true":
            queryset = queryset.filter(is_approved=True)
        return queryset

    def perform_create(self, serializer):
        from django.utils.text import slugify

        name = serializer.validated_data["name"].strip()
        existing = Skill.objects.filter(name__iexact=name).first()
        if existing:
            serializer.instance = existing
            return
        serializer.save(slug=slugify(name)[:80], is_approved=False)


class AcceptInvitationView(APIView):
    """
    Look at an invitation, then accept it.

    GET shows who invited you and in what capacity, without consuming the
    token — nobody should have to commit to an account before seeing what they
    are being asked to join. POST creates the account with the password chosen
    on that same screen and returns a session, so accepting an invitation is
    one form and one click rather than a form, an email and a second link.
    """

    permission_classes = [AllowAny]
    throttle_scope = "registration"

    @extend_schema(responses={200: InvitationPreviewSerializer})
    def get(self, request):
        token = request.query_params.get("token", "")
        invitation = peek_invitation(token)
        return Response(InvitationPreviewSerializer(invitation).data)

    @extend_schema(request=AcceptInvitationSerializer, responses={201: None})
    def post(self, request):
        serializer = AcceptInvitationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = accept_invitation(
            token=data["token"],
            password=data["password"],
            full_name=data.get("full_name", ""),
            programme=data.get("programme"),
            year_of_study=data.get("year_of_study"),
            public_slug=data.get("public_slug", ""),
        )
        return Response(session_for(user), status=status.HTTP_201_CREATED)


class InvitationViewSet(viewsets.ModelViewSet):
    """
    Inviting people who cannot use the open route.

    Restricted to stewards. Students with a University address register
    directly and are never invited; this is for staff, alumni returning to
    mentor, and external partners, whose accounts skip the domain check.
    """

    serializer_class = InvitationSerializer
    permission_classes = [HasPlatformRole]
    required_roles = [RoleGrant.Role.FACULTY_ADVISOR, RoleGrant.Role.PLATFORM_MAINTAINER]
    throttle_scope = "invite"
    http_method_names = ["get", "post", "delete", "head", "options"]
    filterset_fields = ["status", "kind"]
    search_fields = ["email", "full_name"]
    queryset = Invitation.objects.none()

    def get_queryset(self):
        return Invitation.objects.select_related(
            "invited_by", "discipline_area", "accepted_user"
        ).order_by("-created_at")

    @extend_schema(request=CreateInvitationSerializer, responses={201: InvitationSerializer})
    def create(self, request, *args, **kwargs):
        serializer = CreateInvitationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invitation = invite(invited_by=request.user, **serializer.validated_data)
        return Response(InvitationSerializer(invitation).data,
                        status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        revoke_invitation(self.get_object(), actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: None})
    @action(detail=True, methods=["post"])
    def resend(self, request, pk=None):
        delivered = resend_invitation(self.get_object(), actor=request.user)
        return Response({
            "delivered": delivered,
            "detail": "Sent again." if delivered
                      else "Could not send just now — check the email log.",
        })


class AdminMemberViewSet(viewsets.ReadOnlyModelViewSet):
    """
    The member directory as a steward sees it.

    Carries the fields the ordinary directory withholds — email address,
    status, last seen, roles held — because managing access without them is
    guesswork. Restricted accordingly, and every action it offers writes to
    the audit log.
    """

    permission_classes = [HasPlatformRole]
    required_roles = [RoleGrant.Role.FACULTY_ADVISOR, RoleGrant.Role.PLATFORM_MAINTAINER]
    serializer_class = MeSerializer
    lookup_field = "public_slug"
    search_fields = ["full_name", "preferred_name", "email", "public_slug"]
    filterset_fields = ["status", "kind", "school", "programme"]
    queryset = User.objects.none()

    def get_queryset(self):
        return (User.objects.select_related("school", "programme")
                .prefetch_related("role_grants", "skills__skill")
                .order_by("full_name"))

    @extend_schema(request=None, responses={200: MeSerializer})
    @action(detail=True, methods=["post"])
    def suspend(self, request, public_slug=None):
        """
        Suspend an account.

        Separate from moderation's suspension, which attaches to a report and
        a rationale. This is the administrative lever for an account that has
        to be stopped now — it still records who did it and why.
        """
        member = self.get_object()
        reason = (request.data.get("reason") or "").strip()
        if len(reason) < 10:
            raise DomainRuleViolation(
                "Give a reason. An account suspended without one cannot be "
                "explained to the person it happened to, or appealed.",
                code="reason_required",
            )
        if member.is_superuser and member != request.user:
            raise DomainRuleViolation("Superuser accounts cannot be suspended here.")

        member.status = User.Status.SUSPENDED
        member.save(update_fields=["status", "updated_at"])

        from forge.audit.models import AuditEvent
        from forge.audit.services import record as audit

        audit(AuditEvent.Action.MODERATION_ACTION, actor=request.user, target=member,
              metadata={"action": "suspend", "reason": reason})
        return Response(MeSerializer(member).data)

    @extend_schema(request=None, responses={200: MeSerializer})
    @action(detail=True, methods=["post"])
    def reinstate(self, request, public_slug=None):
        member = self.get_object()
        member.status = (User.Status.ALUMNUS if member.deprovisioned_at
                         else User.Status.ACTIVE)
        member.save(update_fields=["status", "updated_at"])

        from forge.accounts.lockout import clear
        from forge.audit.models import AuditEvent
        from forge.audit.services import record as audit

        clear(member.email)
        audit(AuditEvent.Action.MODERATION_ACTION, actor=request.user, target=member,
              metadata={"action": "reinstate"})
        return Response(MeSerializer(member).data)

    @extend_schema(request=None, responses={200: None})
    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, public_slug=None):
        """
        Retire the current password and email a link for choosing a new one.

        There is no self-service reset, on purpose, so this is the only route
        back in for somebody locked out — and a steward doing it leaves an
        audit row naming who acted. The existing password stops working at
        once rather than when the link is used: a reset is usually asked for
        because the old one may be in the wrong hands, and leaving it live
        until the member gets round to their email defeats the request.
        """
        member = self.get_object()
        # Unusable, not merely replaced. Nothing can match it, so the account
        # is reachable only through the link now on its way.
        member.set_unusable_password()
        member.must_change_password = False
        member.save(update_fields=["password", "must_change_password", "updated_at"])

        from forge.accounts.lockout import clear
        from forge.audit.models import AuditEvent
        from forge.audit.services import record as audit

        clear(member.email)
        _, token = PasswordSetup.issue(member, reason=PasswordSetup.Reason.RESET)
        delivered = send_password_setup(member, token,
                                        reason=PasswordSetup.Reason.RESET)
        audit(AuditEvent.Action.PASSWORD_CHANGED, actor=request.user, target=member,
              metadata={"by": "steward reset", "delivered": delivered})
        return Response({
            "delivered": delivered,
            "detail": (
                f"Their password is now unusable and a link for choosing a new "
                f"one has gone to {member.email}."
                if delivered else
                "Their password is now unusable, but the email did not send — "
                "check the email log and send it again."
            ),
        })

    @extend_schema(request=None, responses={200: None})
    @action(detail=True, methods=["post"], url_path="unlock")
    def unlock(self, request, public_slug=None):
        """Clear a sign-in lockout without changing the password."""
        from forge.accounts.lockout import clear, locked_until

        member = self.get_object()
        was_locked = locked_until(member.email) is not None
        clear(member.email)
        return Response({"was_locked": was_locked,
                         "detail": "Sign-in attempts reset."})


class AdminOverviewView(APIView):
    """One call for the administration console's summary row."""

    permission_classes = [HasPlatformRole]
    required_roles = [RoleGrant.Role.FACULTY_ADVISOR, RoleGrant.Role.PLATFORM_MAINTAINER]

    @extend_schema(responses={200: None})
    def get(self, request):
        from datetime import timedelta

        from django.db.models import Count
        from django.utils import timezone

        from forge.common.models_mail import EmailLog
        from forge.contributions.models import Contribution, LedgerEntry
        from forge.projects.models import Project

        week_ago = timezone.now() - timedelta(days=7)
        return Response({
            "members": {
                "total": User.objects.count(),
                "active": User.objects.filter(status=User.Status.ACTIVE).count(),
                "pending": User.objects.filter(status=User.Status.PENDING).count(),
                "suspended": User.objects.filter(status=User.Status.SUSPENDED).count(),
                "alumni": User.objects.filter(status=User.Status.ALUMNUS).count(),
                "joined_this_week": User.objects.filter(created_at__gte=week_ago).count(),
                "never_signed_in": User.objects.filter(last_seen_at__isnull=True).count(),
            },
            "invitations": {
                row["status"]: row["n"]
                for row in Invitation.objects.values("status").annotate(n=Count("id"))
            },
            "roles": {
                row["role"]: row["n"]
                for row in RoleGrant.objects.filter(revoked_at__isnull=True)
                .values("role").annotate(n=Count("id"))
            },
            "projects": {
                row["status"]: row["n"]
                for row in Project.objects.values("status").annotate(n=Count("id"))
            },
            "evidence": {
                "ledger_entries": LedgerEntry.objects.count(),
                "awaiting_confirmation": Contribution.objects.filter(
                    status=Contribution.Status.SUBMITTED).count(),
            },
            # Mail is the thing most likely to be quietly broken, so its health
            # belongs on the first screen a steward sees rather than three
            # clicks away.
            "email": {
                "sent_this_week": EmailLog.objects.filter(
                    status=EmailLog.Status.SENT, created_at__gte=week_ago).count(),
                "failed_this_week": EmailLog.objects.filter(
                    status=EmailLog.Status.FAILED, created_at__gte=week_ago).count(),
            },
        })


class EmailLogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    What the platform has tried to send.

    Exists so that "the email never arrived" has an answer. Stewards only, and
    no message body is stored — verification links and generated passwords
    pass through this path.
    """

    permission_classes = [HasPlatformRole]
    required_roles = [RoleGrant.Role.FACULTY_ADVISOR, RoleGrant.Role.PLATFORM_MAINTAINER]
    filterset_fields = ["status", "category", "template"]
    search_fields = ["to_address", "subject"]

    serializer_class = EmailLogSerializer

    def get_queryset(self):
        from forge.common.models_mail import EmailLog

        return EmailLog.objects.select_related("user").order_by("-created_at")
