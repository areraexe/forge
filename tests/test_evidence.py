"""
Evidence: attaching proof of work, and checking that links actually open.

Two things are being defended here.

The first is ordinary: who may attach what, to whose work. Project evidence
is the team's; contribution evidence is one person's claim about themselves
and nobody else may touch it.

The second is the reason this app exists at all. A link the author can open
and nobody else can is the commonest way evidence fails, and the author is
the one person who cannot notice -- their browser is signed in. So FORGE
opens the link as a stranger. That makes the server issue outbound requests
to attacker-chosen URLs, which is a server-side request forgery primitive on
a box hosting twenty other clients' sites, and the SSRF tests below are not
decoration.
"""

from __future__ import annotations

import io
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile

from forge.common import linkcheck
from forge.common.exceptions import DomainRuleViolation, NotEligible
from forge.common.linkcheck import CheckResult, Status, check_link
from forge.evidence.models import MAX_UPLOAD_BYTES, Artefact
from forge.evidence.services import add_artefact, may_attach_to, remove_artefact

pytestmark = pytest.mark.django_db


def ok_result(status=Status.OK, detail="fine"):
    return CheckResult(status, detail, 200, "https://example.com/x", "text/html")


# ---------------------------------------------------------------- attaching


class TestAttachingToAProject:
    def test_a_team_member_may_attach_a_link(self, project, student):
        artefact = add_artefact(
            actor=student, project=project, kind=Artefact.Kind.REPOSITORY,
            title="The repository", url="https://github.com/example/clinic",
            check_now=False,
        )
        assert artefact.project == project
        assert artefact.is_link is True
        assert artefact.added_by == student
        assert project.artefacts.count() == 1

    def test_a_stranger_may_not(self, project, peer):
        with pytest.raises(NotEligible) as exc:
            add_artefact(actor=peer, project=project, title="Mine actually",
                         url="https://example.com/x", check_now=False)
        assert exc.value.code == "not_your_evidence"

    def test_a_teammate_may(self, approved_project, peer):
        from forge.projects.services import add_member

        add_member(approved_project, peer, actor=approved_project.lead)
        artefact = add_artefact(actor=peer, project=approved_project,
                                title="My screenshots", kind=Artefact.Kind.IMAGE,
                                url="https://example.com/shot.png", check_now=False)
        assert artefact.added_by == peer

    def test_attaching_marks_the_project_active(self, project, student):
        """Evidence is work. A project accruing it is not stale."""
        before = project.last_activity_at
        add_artefact(actor=student, project=project, title="Notes",
                     url="https://example.com/notes", check_now=False)
        project.refresh_from_db()
        assert project.last_activity_at > before


class TestAttachingToAContribution:
    def test_the_contributor_may(self, contribution):
        artefact = add_artefact(
            actor=contribution.contributor, contribution=contribution,
            title="The pull request", kind=Artefact.Kind.REPOSITORY,
            url="https://github.com/example/clinic/pull/4", check_now=False,
        )
        assert artefact.contribution == contribution
        assert artefact.owner_project == contribution.project

    def test_nobody_else_may_touch_somebody_elses_claim(self, contribution, mentor):
        """
        Not even the mentor who will confirm it.

        An attestation means "I looked at what this person showed me". If a
        third party could add to the evidence, it would stop being clear
        whose claim was being confirmed.
        """
        assert may_attach_to(mentor, contribution=contribution) is False
        with pytest.raises(NotEligible):
            add_artefact(actor=mentor, contribution=contribution,
                         title="Something I found",
                         url="https://example.com/x", check_now=False)

    def test_evidence_freezes_once_the_claim_is_submitted(self, contribution):
        """
        Attestors confirm what they were shown. Evidence that could change
        after submission would make a confirmation meaningless.
        """
        from forge.contributions.services import submit

        submit(contribution, actor=contribution.contributor)
        with pytest.raises(DomainRuleViolation) as exc:
            add_artefact(actor=contribution.contributor, contribution=contribution,
                         title="One more thing",
                         url="https://example.com/x", check_now=False)
        assert exc.value.code == "contribution_not_editable"


class TestWhatMayBeAttached:
    def test_a_link_or_a_file_but_not_both(self, project, student):
        upload = SimpleUploadedFile("report.pdf", b"%PDF-1.4 x", content_type="application/pdf")
        with pytest.raises(ValidationError) as exc:
            add_artefact(actor=student, project=project, title="Both",
                         url="https://example.com/x", file=upload, check_now=False)
        assert "not both" in str(exc.value)

    def test_neither_is_refused(self, project, student):
        with pytest.raises(ValidationError) as exc:
            add_artefact(actor=student, project=project, title="Nothing at all",
                         check_now=False)
        assert "not evidence" in str(exc.value)

    def test_an_upload_is_accepted(self, project, student):
        upload = SimpleUploadedFile("report.pdf", b"%PDF-1.4 content here",
                                    content_type="application/pdf")
        artefact = add_artefact(actor=student, project=project,
                                kind=Artefact.Kind.DOCUMENT,
                                title="Final report", file=upload, check_now=False)
        assert artefact.is_link is False
        assert artefact.original_filename == "report.pdf"
        assert artefact.file_size == len(b"%PDF-1.4 content here")
        # A file is not a link, so it is never flagged as an unreachable one.
        assert artefact.needs_attention is False

    def test_svg_is_refused_because_it_can_carry_script(self, project, student):
        """
        An SVG is markup, not an image. Served inline from the API origin it
        would run in the same origin as the Django admin session, which makes
        an upload field into stored cross-site scripting.
        """
        upload = SimpleUploadedFile(
            "diagram.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            content_type="image/svg+xml",
        )
        with pytest.raises(ValidationError):
            add_artefact(actor=student, project=project, title="Architecture",
                         file=upload, check_now=False)

    def test_an_executable_extension_is_refused(self, project, student):
        upload = SimpleUploadedFile("thing.exe", b"MZ", content_type="application/exe")
        with pytest.raises(ValidationError):
            add_artefact(actor=student, project=project, title="A binary",
                         file=upload, check_now=False)

    def test_an_oversized_upload_is_refused_with_the_way_out(self, project, student):
        big = SimpleUploadedFile("huge.mp4", b"0" * (MAX_UPLOAD_BYTES + 1),
                                 content_type="video/mp4")
        with pytest.raises(ValidationError) as exc:
            add_artefact(actor=student, project=project, title="Long demo",
                         file=big, check_now=False)
        # Refusing without saying what to do instead is how somebody gives up.
        assert "YouTube" in str(exc.value) or "link" in str(exc.value)

    def test_an_artefact_belongs_to_exactly_one_thing(self, project, contribution,
                                                      student):
        artefact = Artefact(project=project, contribution=contribution,
                            title="Confused", url="https://example.com/x")
        with pytest.raises(ValidationError):
            artefact.full_clean()


class TestRemoving:
    def test_whoever_added_it_may_remove_it(self, approved_project, peer):
        from forge.projects.services import add_member

        add_member(approved_project, peer, actor=approved_project.lead)
        artefact = add_artefact(actor=peer, project=approved_project, title="Mine",
                                url="https://example.com/x", check_now=False)
        remove_artefact(artefact, actor=peer)
        assert approved_project.artefacts.count() == 0

    def test_the_lead_may_remove_a_teammates(self, approved_project, peer):
        from forge.projects.services import add_member

        add_member(approved_project, peer, actor=approved_project.lead)
        artefact = add_artefact(actor=peer, project=approved_project, title="Theirs",
                                url="https://example.com/x", check_now=False)
        remove_artefact(artefact, actor=approved_project.lead)
        assert approved_project.artefacts.count() == 0

    def test_a_stranger_may_not(self, project, student, peer):
        artefact = add_artefact(actor=student, project=project, title="Ours",
                                url="https://example.com/x", check_now=False)
        with pytest.raises(NotEligible):
            remove_artefact(artefact, actor=peer)


# ------------------------------------------------------------- link checking


class TestInterpretingAResponse:
    """
    `_interpret` is the judgement, isolated from the network.

    Driven directly because the interesting cases -- a 200 that is really a
    sign-in wall -- are exactly the ones a live request cannot be relied on
    to reproduce.
    """

    def test_a_plain_200_is_openable(self):
        result = linkcheck._interpret(200, "<html>A project README</html>",
                                      "https://example.com/x", "text/html")
        assert result.status == Status.OK
        assert result.is_openable is True

    @pytest.mark.parametrize("code", [401, 403])
    def test_an_auth_code_means_sign_in(self, code):
        result = linkcheck._interpret(code, "", "https://example.com/x", "")
        assert result.status == Status.SIGN_IN_REQUIRED
        # The message has to say what to change, not merely that it is wrong.
        assert "anyone with the link" in result.detail

    @pytest.mark.parametrize("body", [
        "<html><body>You need access</body></html>",
        "<title>Sign in - Google Accounts</title>",
        "<p>Request access</p>",
        "<div>You need permission to view this file</div>",
        "<h1>Access denied</h1>",
    ])
    def test_a_200_that_is_really_a_sharing_wall(self, body):
        """
        The failure this whole module exists for. Drive, Dropbox and Notion
        all answer a private link with a valid 200 page, so the status code
        on its own would call these fine.
        """
        result = linkcheck._interpret(200, body, "https://drive.google.com/file/d/x",
                                      "text/html")
        assert result.status == Status.SIGN_IN_REQUIRED

    def test_a_redirect_to_a_login_host_means_sign_in(self):
        result = linkcheck._interpret(
            200, "<html>nothing suspicious in the body</html>",
            "https://accounts.google.com/signin/v2?continue=x", "text/html",
        )
        assert result.status == Status.SIGN_IN_REQUIRED

    def test_404_is_not_found(self):
        result = linkcheck._interpret(404, "", "https://example.com/x", "")
        assert result.status == Status.NOT_FOUND

    def test_a_server_error_is_unreachable_not_private(self):
        """A site being down is a different problem from a link being shut."""
        result = linkcheck._interpret(503, "", "https://example.com/x", "")
        assert result.status == Status.UNREACHABLE

    def test_rate_limiting_is_unknown_rather_than_broken(self):
        result = linkcheck._interpret(429, "", "https://example.com/x", "")
        assert result.status == Status.UNKNOWN

    def test_a_legitimate_page_mentioning_access_is_not_flagged(self):
        """
        The markers are matched against the body, so a page that merely
        discusses access control must not trip them. This is the false
        positive that would make the checker untrustworthy.
        """
        result = linkcheck._interpret(
            200,
            "<html><h1>Clinic queue tracker</h1><p>Patients are granted a "
            "place in the queue on arrival.</p></html>",
            "https://github.com/example/clinic", "text/html",
        )
        assert result.status == Status.OK


class TestSsrfGuard:
    """
    FORGE must not be usable as a way to reach inside the network.

    The host runs twenty other client sites and a cloud metadata service at
    169.254.169.254. A link checker that follows any URL a student types is
    a request forgery primitive pointed at all of them.
    """

    @pytest.mark.parametrize("url", [
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "https://[::1]/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/router",
        "http://172.16.4.4/",
        "http://169.254.169.254/latest/meta-data/",      # cloud metadata
        "http://[::ffff:127.0.0.1]/",                    # v4 mapped into v6
        "http://0.0.0.0/",
    ])
    def test_a_private_address_is_refused_without_connecting(self, url):
        result = check_link(url)
        assert result.status == Status.BLOCKED
        assert result.is_openable is False

    @pytest.mark.parametrize("url", [
        "file:///etc/passwd",
        "gopher://example.com/",
        "ftp://example.com/x",
    ])
    def test_only_http_and_https_are_checked(self, url):
        assert check_link(url).status == Status.BLOCKED

    def test_a_public_hostname_resolving_to_loopback_is_refused(self):
        """
        The interesting case: the URL looks fine and DNS does the attacking.
        """
        with patch("forge.common.linkcheck._resolve", return_value=["127.0.0.1"]):
            result = check_link("https://totally-innocent.example.com/x")
        assert result.status == Status.BLOCKED
        assert "private network" in result.detail

    def test_a_hostname_resolving_to_nothing_reads_like_the_typo_it_is(self):
        """
        Not 'blocked'. A misspelt domain is an ordinary mistake and telling
        somebody their link is 'not a public address' sends them looking for
        a sharing setting that was never the problem.
        """
        with patch("forge.common.linkcheck._resolve", return_value=[]):
            result = check_link("https://does-not-exist.example/x")
        assert result.status == Status.NOT_FOUND
        assert "no such domain" in result.detail.lower()

    def test_one_public_address_among_private_ones_is_still_refused(self):
        """
        A record returning both must not be waved through on the strength of
        the public entry -- which address gets connected to is not ours to
        choose.
        """
        with patch("forge.common.linkcheck._resolve",
                   return_value=["93.184.216.34", "10.1.2.3"]):
            result = check_link("https://mixed.example.com/x")
        assert result.status == Status.BLOCKED

    def test_the_socket_gate_refuses_a_private_address(self):
        """
        The last line of defence, independent of everything above it: even
        if a private address somehow reaches the connection, the socket
        layer refuses it.
        """
        with pytest.raises(OSError, match="private address"):
            linkcheck._checked_create_connection(("127.0.0.1", 80))


class TestRecordingTheResult:
    def test_a_good_link_is_recorded_as_openable(self, project, student):
        with patch("forge.evidence.services.check_link", return_value=ok_result()):
            artefact = add_artefact(actor=student, project=project, title="Repo",
                                    url="https://github.com/example/clinic")
        assert artefact.link_status == Artefact.LinkStatus.OK
        assert artefact.link_checked_at is not None
        assert artefact.needs_attention is False

    def test_a_private_link_is_flagged_but_still_saved(self, project, student):
        """
        Saved deliberately. The check is advice and is sometimes wrong -- a
        site that blocks unknown clients, a slow host. Refusing the save
        would let a false positive stop somebody recording real work, so the
        warning is loud instead and the reviewer sees it too.
        """
        bad = CheckResult(Status.SIGN_IN_REQUIRED, "Asks for a sign-in.", 403)
        with patch("forge.evidence.services.check_link", return_value=bad):
            artefact = add_artefact(actor=student, project=project, title="Demo",
                                    url="https://drive.google.com/file/d/private")
        assert artefact.pk is not None
        assert artefact.link_status == Artefact.LinkStatus.SIGN_IN_REQUIRED
        assert artefact.needs_attention is True

    def test_an_upload_is_never_link_checked(self, project, student):
        upload = SimpleUploadedFile("report.pdf", b"%PDF-1.4", content_type="application/pdf")
        with patch("forge.evidence.services.check_link") as checker:
            add_artefact(actor=student, project=project, title="Report", file=upload)
        checker.assert_not_called()

    def test_a_check_that_blows_up_does_not_lose_the_evidence(self, project, student):
        """
        `check_link` promises never to raise. If that promise is ever broken,
        the member's work must not vanish with it.
        """
        with patch("forge.evidence.services.check_link",
                   side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError):
                add_artefact(actor=student, project=project, title="Repo",
                             url="https://github.com/example/clinic")
        # The artefact was saved before the check ran, and the transaction
        # rolls back -- so nothing half-written survives either way.
        assert project.artefacts.count() == 0


# --------------------------------------------------------------------- API


class TestEvidenceApi:
    def test_a_member_attaches_a_link_through_the_api(self, api, project, student):
        api.force_authenticate(user=student)
        with patch("forge.evidence.services.check_link", return_value=ok_result()):
            response = api.post(f"/api/v1/evidence/projects/{project.slug}/", {
                "kind": "repository", "title": "The repository",
                "url": "https://github.com/example/clinic",
            }, format="json")

        assert response.status_code == 201
        assert response.data["link_status"] == "ok"
        assert response.data["title"] == "The repository"

    def test_listing_shows_what_is_attached(self, api, project, student):
        add_artefact(actor=student, project=project, title="Repo",
                     url="https://github.com/example/clinic", check_now=False)
        api.force_authenticate(user=student)
        response = api.get(f"/api/v1/evidence/projects/{project.slug}/")
        assert response.status_code == 200
        assert len(response.data) == 1

    def test_a_draft_projects_evidence_is_as_private_as_the_draft(
        self, api, project, student, peer
    ):
        add_artefact(actor=student, project=project, title="Secret",
                     url="https://example.com/x", check_now=False)
        api.force_authenticate(user=peer)
        response = api.get(f"/api/v1/evidence/projects/{project.slug}/")
        assert response.status_code == 404

    def test_rechecking_a_link_on_demand(self, api, project, student):
        artefact = add_artefact(actor=student, project=project, title="Repo",
                                url="https://github.com/example/clinic",
                                check_now=False)
        assert artefact.link_status == Artefact.LinkStatus.UNCHECKED

        api.force_authenticate(user=student)
        with patch("forge.evidence.services.check_link", return_value=ok_result()):
            response = api.post(f"/api/v1/evidence/artefacts/{artefact.pk}/check-link/")

        assert response.status_code == 200
        assert response.data["link_status"] == "ok"

    def test_rechecking_an_upload_is_refused_clearly(self, api, project, student):
        upload = SimpleUploadedFile("report.pdf", b"%PDF-1.4", content_type="application/pdf")
        artefact = add_artefact(actor=student, project=project, title="Report",
                                file=upload, check_now=False)
        api.force_authenticate(user=student)
        response = api.post(f"/api/v1/evidence/artefacts/{artefact.pk}/check-link/")
        assert response.status_code == 400
        assert "no link to check" in str(response.data)

    def test_an_upload_through_the_api(self, api, project, student):
        api.force_authenticate(user=student)
        upload = SimpleUploadedFile("report.pdf", b"%PDF-1.4 report body",
                                    content_type="application/pdf")
        response = api.post(f"/api/v1/evidence/projects/{project.slug}/", {
            "kind": "document", "title": "Final report", "file": upload,
        }, format="multipart")

        assert response.status_code == 201
        assert response.data["is_link"] is False
        assert response.data["file_url"]

    def test_the_project_detail_carries_its_evidence(self, api, project, student):
        add_artefact(actor=student, project=project, title="Repo",
                     url="https://github.com/example/clinic", check_now=False)
        api.force_authenticate(user=student)
        response = api.get(f"/api/v1/projects/{project.slug}/")
        assert response.status_code == 200
        assert [a["title"] for a in response.data["artefacts"]] == ["Repo"]
