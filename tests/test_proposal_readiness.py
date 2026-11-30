"""
What a proposal must have, and when.

The requirements are staged rather than demanded up front. A student with a
real problem and no plan yet is exactly who FORGE is for, and a form that
refuses to save until every field is filled turns a half-formed good idea
into no idea at all. So each gate asks only for what the *next* step
genuinely cannot proceed without:

  submit    what it is, what it solves, what skills it needs
  recruit   at least one role, because nobody can apply to nothing
  complete  objectives to be judged against, and evidence to judge

These tests pin the staging in both directions: that the early gates let an
unfinished idea through, and that the later ones do not.
"""

from __future__ import annotations

import pytest

from forge.common.exceptions import DomainRuleViolation
from forge.projects.models import Project, ProjectRole
from forge.projects.services import submit_for_review, transition

pytestmark = pytest.mark.django_db


class TestSavingAnUnfinishedDraft:
    def test_a_draft_can_be_saved_with_almost_nothing(self, api, student):
        """
        The draft has to survive the moment the idea arrives. A student who
        cannot save until they have objectives keeps the proposal in a notes
        app, which is where half of them are abandoned.
        """
        api.force_authenticate(user=student)
        response = api.post("/api/v1/projects/", {
            "title": "Something about clinic queues",
        }, format="json")

        assert response.status_code == 201
        assert response.data["status"] == "draft"

    def test_a_draft_can_be_filled_in_over_time(self, api, student, area, skill):
        api.force_authenticate(user=student)
        created = api.post("/api/v1/projects/", {"title": "Clinic queues"},
                           format="json")
        slug = created.data["slug"]

        first = api.get(f"/api/v1/projects/{slug}/")
        assert first.data["readiness"]["can_submit"] is False

        api.patch(f"/api/v1/projects/{slug}/", {
            "summary": "A way for patients to see the queue.",
            "problem_statement": "Patients wait without knowing how long.",
            "discipline_area_ids": [str(area.id)],
            "skill_ids": [str(skill.id)],
        }, format="json")

        after = api.get(f"/api/v1/projects/{slug}/")
        assert after.data["readiness"]["can_submit"] is True
        assert after.data["readiness"]["missing_to_submit"] == []


class TestReadinessChecklist:
    def test_a_bare_draft_knows_everything_it_is_missing(self, bare_project):
        missing = bare_project.missing_to_submit()
        assert any("summary" in item for item in missing)
        assert any("problem" in item for item in missing)
        assert any("skill" in item for item in missing)
        assert any("discipline" in item for item in missing)

    def test_objectives_are_not_wanted_until_completion(self, bare_project):
        """The single most important line here: objectives are a later concern."""
        assert not any("objective" in item
                       for item in bare_project.missing_to_submit())
        assert any("objectives" in item
                   for item in bare_project.missing_to_complete())

    def test_roles_are_not_wanted_until_recruiting(self, bare_project):
        assert not any("role" in item for item in bare_project.missing_to_submit())
        assert any("role" in item for item in bare_project.missing_to_recruit())

    def test_a_complete_proposal_reports_itself_ready(self, project):
        readiness = project.readiness
        assert readiness["can_submit"] is True
        assert readiness["missing_to_submit"] == []

    def test_readiness_is_visible_through_the_api(self, api, project, student):
        api.force_authenticate(user=student)
        response = api.get(f"/api/v1/projects/{project.slug}/")
        readiness = response.data["readiness"]
        assert readiness["can_submit"] is True
        assert readiness["can_recruit"] is False          # no roles yet
        assert readiness["can_complete"] is False         # no evidence yet

    def test_a_reviewer_sees_the_same_checklist(self, api, project, mentor):
        """
        Not private to the lead. A reviewer deciding whether a proposal is
        ready, and a student deciding whether to join, both benefit from
        seeing exactly what the lead sees.
        """
        submit_for_review(project, actor=project.lead)
        api.force_authenticate(user=mentor)
        response = api.get(f"/api/v1/projects/{project.slug}/")
        assert "readiness" in response.data


class TestRecruitingNeedsARole:
    def test_a_project_with_no_roles_is_not_on_the_recruiting_board(
        self, approved_project_without_roles
    ):
        """
        Approval moves a project to RECRUITING before its lead has written
        any roles. A board full of projects with nothing to apply for wastes
        the time of exactly the students it is meant to serve.
        """
        project = approved_project_without_roles
        assert project.status == Project.Status.RECRUITING
        assert not project.roles.exists()
        assert project not in Project.objects.recruiting()

    def test_adding_a_role_puts_it_on_the_board(self, approved_project_without_roles):
        project = approved_project_without_roles
        ProjectRole.objects.create(project=project, title="Backend",
                                   description="Build the API.", slots=1)
        assert project in Project.objects.recruiting()

    def test_a_fully_staffed_project_comes_off_the_board(
        self, approved_project_without_roles, peer
    ):
        from forge.projects.services import add_member

        project = approved_project_without_roles
        role = ProjectRole.objects.create(project=project, title="Backend",
                                          description="Build the API.", slots=1)
        assert project in Project.objects.recruiting()

        add_member(project, peer, role=role, actor=project.lead)
        assert project not in Project.objects.recruiting()

    def test_one_full_role_and_one_empty_one_still_counts_as_recruiting(
        self, approved_project_without_roles, peer
    ):
        """
        The case a naive join gets wrong: counting memberships across all
        roles compares each role's slots against the whole team size.
        """
        from forge.projects.services import add_member

        project = approved_project_without_roles
        full = ProjectRole.objects.create(project=project, title="Backend",
                                          description="API.", slots=1)
        ProjectRole.objects.create(project=project, title="Designer",
                                   description="Screens.", slots=1)
        add_member(project, peer, role=full, actor=project.lead)

        assert project in Project.objects.recruiting()

    def test_a_closed_role_does_not_count(self, approved_project_without_roles):
        project = approved_project_without_roles
        ProjectRole.objects.create(project=project, title="Backend",
                                   description="API.", slots=2, is_open=False)
        assert project not in Project.objects.recruiting()


class TestCompletionNeedsEvidence:
    def _drive_to_documenting(self, project):
        for status in (Project.Status.BUILDING, Project.Status.IN_REVIEW,
                       Project.Status.DOCUMENTING):
            transition(project, status, actor=project.lead)

    def test_completion_without_evidence_is_refused(self, approved_project):
        self._drive_to_documenting(approved_project)
        with pytest.raises(DomainRuleViolation) as exc:
            transition(approved_project, Project.Status.COMPLETED,
                       actor=approved_project.lead)
        assert exc.value.code == "incomplete_for_completion"
        assert "evidence" in str(exc.value.detail)

    def test_completion_without_objectives_is_refused(self, approved_project,
                                                      attach_evidence):
        approved_project.objectives = ""
        approved_project.save(update_fields=["objectives"])
        attach_evidence(approved_project)
        self._drive_to_documenting(approved_project)

        with pytest.raises(DomainRuleViolation) as exc:
            transition(approved_project, Project.Status.COMPLETED,
                       actor=approved_project.lead)
        assert "objectives" in str(exc.value.detail)

    def test_with_both_it_completes(self, approved_project, attach_evidence):
        attach_evidence(approved_project)
        self._drive_to_documenting(approved_project)
        transition(approved_project, Project.Status.COMPLETED,
                   actor=approved_project.lead)

        approved_project.refresh_from_db()
        assert approved_project.status == Project.Status.COMPLETED

    def test_objectives_can_still_be_written_late(self, api, approved_project,
                                                  attach_evidence):
        """
        The dead end this exists to prevent.

        Objectives are not required to propose but are required to complete,
        so a project can reach the end never having had any. Editing used to
        stop at BUILDING — which meant the one field such a project needed
        was the one field it could no longer reach, and it could never be
        finished by anybody.
        """
        approved_project.objectives = ""
        approved_project.save(update_fields=["objectives"])
        attach_evidence(approved_project)
        self._drive_to_documenting(approved_project)

        api.force_authenticate(user=approved_project.lead)
        response = api.patch(f"/api/v1/projects/{approved_project.slug}/", {
            "objectives": "A tool used by at least one clinic.",
        }, format="json")
        assert response.status_code == 200

        completed = api.post(
            f"/api/v1/projects/{approved_project.slug}/transition/",
            {"to_status": "completed"}, format="json",
        )
        assert completed.status_code == 200

    def test_objectives_already_written_cannot_be_rewritten_late(
        self, api, approved_project, attach_evidence
    ):
        """
        Filling a blank is allowed; rewriting is not. Changing what the team
        was judged on, after it has been judged, is the thing the stage lock
        was there for in the first place.
        """
        assert approved_project.objectives
        attach_evidence(approved_project)
        self._drive_to_documenting(approved_project)

        api.force_authenticate(user=approved_project.lead)
        response = api.patch(f"/api/v1/projects/{approved_project.slug}/", {
            "objectives": "Actually we meant something much easier.",
        }, format="json")
        assert response.status_code == 403
        assert "already been written" in str(response.data)

    def test_nothing_else_can_be_changed_late(self, api, approved_project,
                                              attach_evidence):
        approved_project.objectives = ""
        approved_project.save(update_fields=["objectives"])
        attach_evidence(approved_project)
        self._drive_to_documenting(approved_project)

        api.force_authenticate(user=approved_project.lead)
        response = api.patch(f"/api/v1/projects/{approved_project.slug}/", {
            "objectives": "A tool used by at least one clinic.",
            "summary": "A completely different project, actually.",
        }, format="json")
        assert response.status_code == 403
        assert "only the objectives" in str(response.data).lower()

    def test_the_gate_cannot_be_walked_around_through_the_api(
        self, api, approved_project
    ):
        """
        Completion is reachable through the generic transition endpoint, so
        the check lives in `transition` rather than in a view action --
        anything gated only in a view can be reached another way.
        """
        self._drive_to_documenting(approved_project)
        api.force_authenticate(user=approved_project.lead)
        response = api.post(
            f"/api/v1/projects/{approved_project.slug}/transition/",
            {"to_status": "completed"}, format="json",
        )
        assert response.status_code == 400
        assert "evidence" in str(response.data).lower()
