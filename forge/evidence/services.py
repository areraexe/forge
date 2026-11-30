"""
Adding, checking and removing evidence.

Who may attach what, and to whose work, is the only interesting question
here, and it is answered in one place: `may_attach_to`.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

from forge.accounts.services import check_may_act
from forge.audit.models import AuditEvent
from forge.audit.services import record as audit
from forge.common.exceptions import DomainRuleViolation, NotEligible
from forge.common.linkcheck import check_link

from .models import Artefact

logger = logging.getLogger("forge.evidence")


def may_attach_to(user, *, project=None, contribution=None) -> bool:
    """
    May this member attach evidence here?

    Project evidence is the team's shared record of what was built, so any
    active member may add to it, and the lead or a steward may remove
    anything. Contribution evidence backs one person's claim about their own
    work, so only that person may touch it -- a lead adding evidence to
    somebody else's claim would blur who is asserting what, which is the one
    thing the attestation design depends on staying clear.
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if contribution is not None:
        return contribution.contributor_id == user.id
    if project is not None:
        return project.is_member(user) or project.may_manage(user)
    return False


def may_remove(user, artefact: Artefact) -> bool:
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser or artefact.added_by_id == user.id:
        return True
    if artefact.contribution_id:
        # Not even the lead. See may_attach_to.
        return False
    project = artefact.project
    return bool(project and project.may_manage(user))


@transaction.atomic
def add_artefact(
    *,
    actor,
    project=None,
    contribution=None,
    kind: str = Artefact.Kind.OTHER,
    title: str,
    description: str = "",
    url: str = "",
    file=None,
    check_now: bool = True,
) -> Artefact:
    """
    Attach one piece of evidence.

    The link check runs here, before the member leaves the page, because the
    whole value of checking is that *they* find out rather than their mentor.
    It is best-effort: a check that fails or times out leaves the artefact
    saved and the status honest about not knowing.
    """
    check_may_act(actor)
    if not may_attach_to(actor, project=project, contribution=contribution):
        raise NotEligible(
            "You can add evidence to your own contributions, and to projects you "
            "are a member of.",
            code="not_your_evidence",
        )
    if contribution is not None and not contribution.is_editable:
        raise DomainRuleViolation(
            "That contribution has already been submitted, so its evidence is "
            "fixed. Attestors are confirming what they were shown -- if evidence "
            "could change afterwards, a confirmation would not mean anything.",
            code="contribution_not_editable",
        )

    artefact = Artefact(
        project=project, contribution=contribution, kind=kind,
        title=title.strip(), description=description.strip(),
        url=(url or "").strip(), added_by=actor,
    )
    if file is not None:
        artefact.file = file
        artefact.original_filename = getattr(file, "name", "")[:255]
        artefact.file_size = getattr(file, "size", None)
    artefact.full_clean()
    artefact.save()

    if artefact.is_link and check_now:
        verify_link(artefact)

    owner = project or contribution
    audit(AuditEvent.Action.EVIDENCE_ADDED, actor=actor, target=owner,
          metadata={"artefact": str(artefact.pk), "kind": kind,
                    "is_link": artefact.is_link,
                    "link_status": artefact.link_status})
    if (project or contribution.project) is not None:
        (project or contribution.project).touch_activity()
    return artefact


def verify_link(artefact: Artefact) -> Artefact:
    """
    Re-open the link and record what an outsider would get.

    Never raises: `check_link` already swallows everything, and this is called
    from inside request handling where a checker that can fail the request
    would be worse than no checker.
    """
    if not artefact.is_link:
        return artefact
    result = check_link(artefact.url)
    artefact.record_check(result)
    return artefact


@transaction.atomic
def remove_artefact(artefact: Artefact, *, actor) -> None:
    check_may_act(actor)
    if not may_remove(actor, artefact):
        raise NotEligible(
            "Only the person who added this, or whoever manages the project, "
            "can remove it.",
            code="not_yours_to_remove",
        )
    if artefact.contribution_id and not artefact.contribution.is_editable:
        raise DomainRuleViolation(
            "That contribution has been submitted, so its evidence can no longer "
            "be removed.",
            code="contribution_not_editable",
        )
    owner = artefact.project or artefact.contribution
    audit(AuditEvent.Action.EVIDENCE_REMOVED, actor=actor, target=owner,
          metadata={"artefact": str(artefact.pk), "title": artefact.title})
    artefact.delete()
