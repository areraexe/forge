"""Shared fixtures."""

from __future__ import annotations

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from forge.accounts.models import (
    DisciplineArea,
    Programme,
    RoleGrant,
    School,
    Skill,
    User,
)
from forge.projects.models import Membership, Project, ProjectRole
from forge.recognition.models import Level


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """
    Start every test with empty throttle and lockout counters.

    Both are cache-backed and keyed by address or IP, and the cache outlives a
    test. Without this, a test that signs in a few times spends the budget of
    whichever test happens to run after it in the same minute, and the suite
    fails differently depending on what else is in it -- which is what
    happened when the password-setup tests were added. Tests that exercise
    throttling accumulate within themselves and are unaffected.
    """
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def school(db):
    return School.objects.create(name="School of Science and Technology", code="SST")


@pytest.fixture
def other_school(db):
    return School.objects.create(name="School of Health Sciences", code="SHS")


@pytest.fixture
def programme(school):
    return Programme.objects.create(
        school=school, name="BSc. Cyber Security and Digital Forensics",
        code="BSC-CSDF",
    )


@pytest.fixture
def area(db):
    return DisciplineArea.objects.create(name="Software and Systems",
                                         slug="software-and-systems")


@pytest.fixture
def skill(db):
    return Skill.objects.create(name="Django", slug="django", is_approved=True)


@pytest.fixture
def levels(db):
    Level.objects.create(name="Apprentice", slug="apprentice", rank=1, min_points=0)
    Level.objects.create(name="Builder", slug="builder", rank=2, min_points=60,
                         min_confirmed_contributions=5, min_completed_projects=1)
    Level.objects.create(name="Master Builder", slug="master-builder", rank=4,
                         min_points=600, requires_teaching=True)


def make_user(email: str, name: str, *, school=None, programme=None,
              kind=User.Kind.STUDENT, status=User.Status.ACTIVE, slug=None):
    user = User(
        email=email, full_name=name, kind=kind, status=status,
        public_slug=slug or email.split("@")[0].replace(".", "-"),
        school=school, programme=programme,
        email_verified_at=timezone.now() if status != User.Status.PENDING else None,
        recovery_email=f"{email.split('@')[0]}@personal.example",
    )
    user.set_password("a-long-enough-password")
    user.save()
    return user


@pytest.fixture
def user_factory(db):
    """Make an arbitrary member. Exposed as a fixture so test modules do not
    have to import across the tests package."""
    return make_user


@pytest.fixture
def student(school, programme):
    return make_user("amina.wanjiru@ouk.ac.ke", "Amina Wanjiru",
                     school=school, programme=programme)


@pytest.fixture
def peer(school, programme):
    return make_user("brian.otieno@ouk.ac.ke", "Brian Otieno",
                     school=school, programme=programme)


@pytest.fixture
def nurse(other_school):
    return make_user("cynthia.mwangi@ouk.ac.ke", "Cynthia Mwangi", school=other_school)


@pytest.fixture
def mentor(db, school):
    user = make_user("dr.kamau@ouk.ac.ke", "Dr Joseph Kamau", school=school,
                     kind=User.Kind.STAFF)
    RoleGrant.objects.create(user=user, role=RoleGrant.Role.MENTOR)
    return user


@pytest.fixture
def advisor(db):
    user = make_user("advisor@ouk.ac.ke", "Faculty Advisor", kind=User.Kind.STAFF)
    RoleGrant.objects.create(user=user, role=RoleGrant.Role.FACULTY_ADVISOR)
    return user


@pytest.fixture
def project(student, area, skill):
    """
    A complete proposal: everything filled in, ready to submit.

    Deliberately complete, so that a test exercising something else is not
    tripped by the submission gate. Tests about the gate itself build their
    own partial projects -- see `bare_project`.
    """
    project = Project.objects.create(
        title="Clinic queue tracker",
        summary="A tool for tracking patient queues at a rural clinic.",
        problem_statement="Patients wait without knowing how long.",
        objectives="A working web tool used by at least one clinic.",
        lead=student,
    )
    project.discipline_areas.add(area)
    project.skills_needed.add(skill)
    Membership.objects.create(project=project, user=student, is_lead=True)
    return project


@pytest.fixture
def bare_project(student):
    """
    A proposal with nothing on it but a title and a lead.

    The starting point a student actually has: an idea and no plan. Tests
    that check what the platform demands, and when, build up from here.
    """
    project = Project.objects.create(title="An idea I have not thought through",
                                     lead=student)
    Membership.objects.create(project=project, user=student, is_lead=True)
    return project


@pytest.fixture
def role(project, skill):
    role = ProjectRole.objects.create(project=project, title="Backend developer",
                                      description="Build the API.", slots=2)
    role.required_skills.add(skill)
    return role


@pytest.fixture
def approved_project(project, role, mentor):
    """A project past review, recruiting, with a mentor attached."""
    from forge.projects.models import ProjectReview
    from forge.projects.services import review_proposal, submit_for_review

    submit_for_review(project, actor=project.lead)
    review_proposal(project, reviewer=mentor,
                    decision=ProjectReview.Decision.APPROVED,
                    reasons="Scope is realistic and the objectives are clear.")
    project.refresh_from_db()
    return project


@pytest.fixture
def approved_project_without_roles(project, mentor):
    """
    Approved, but with nothing to apply for yet.

    The ordinary state immediately after review now that roles are not
    required to submit: the lead has approval and has not yet worked out who
    they need.
    """
    from forge.projects.models import ProjectReview
    from forge.projects.services import review_proposal, submit_for_review

    submit_for_review(project, actor=project.lead)
    review_proposal(project, reviewer=mentor,
                    decision=ProjectReview.Decision.APPROVED,
                    reasons="Worth doing. Work out the team as you go.")
    project.refresh_from_db()
    return project


@pytest.fixture
def contribution(approved_project):
    """A draft contribution by the project's lead, not yet submitted."""
    from forge.contributions.models import Contribution, Dimension

    return Contribution.objects.create(
        project=approved_project, contributor=approved_project.lead,
        dimension=Dimension.DELIVERY,
        description="Built the queue model and its tests.",
        effort_hours=12,
    )


@pytest.fixture
def attach_evidence():
    """
    Give a project something to show for itself.

    Completion requires evidence, so any test that drives a project to the
    end needs this. Offered as a fixture rather than repeated inline so that
    a change to what completion demands lands in one place.
    """
    def _attach(project, *, actor=None, url="https://example.com/demo",
                kind="video", title="Demonstration video"):
        from forge.evidence.services import add_artefact

        return add_artefact(actor=actor or project.lead, project=project,
                            title=title, kind=kind, url=url, check_now=False)

    return _attach


def auth(client: APIClient, user: User) -> APIClient:
    client.force_authenticate(user=user)
    return client
