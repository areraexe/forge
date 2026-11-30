"""
Re-open evidence links and record what an outsider would get now.

Sharing settings rot. A Drive folder gets tidied, a repository goes private
when somebody leaves, a free deployment expires, a university account is
closed at graduation. A portfolio pointing at four hundred dead links is
worth less than one pointing at none, so the checks are repeated rather than
done once at upload and trusted forever.

Run nightly:

    */30 7-22 * * *  cd /var/www/forge-api && .venv/bin/python manage.py \
                     recheck_links --limit 100
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from forge.evidence.models import Artefact
from forge.evidence.services import verify_link


class Command(BaseCommand):
    help = "Re-check evidence links that have not been looked at lately."

    def add_arguments(self, parser):
        parser.add_argument(
            "--older-than-days", type=int, default=30,
            help="Only re-check links last checked before this many days ago "
                 "(and links never checked). Default 30.",
        )
        parser.add_argument(
            "--limit", type=int, default=100,
            help="Most links to check in one run. Each is an outbound request "
                 "with a timeout, so a large batch takes real time.",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="List what would be checked and stop.",
        )

    def handle(self, *args, **options):
        from django.db.models import Q
        from django.utils import timezone

        cutoff = timezone.now() - timezone.timedelta(days=options["older_than_days"])
        queryset = (
            Artefact.objects.exclude(url="")
            .filter(Q(link_checked_at__isnull=True) | Q(link_checked_at__lt=cutoff))
            .select_related("project", "contribution")
            .order_by("link_checked_at")[: options["limit"]]
        )

        if options["dry_run"]:
            for artefact in queryset:
                self.stdout.write(f"  would check {artefact.url}")
            self.stdout.write(self.style.SUCCESS(f"{len(queryset)} link(s) due."))
            return

        checked = broke = recovered = 0
        for artefact in queryset:
            was_fine = artefact.link_status == Artefact.LinkStatus.OK
            verify_link(artefact)
            checked += 1

            if was_fine and artefact.needs_attention:
                broke += 1
                # Worth saying out loud: something that used to work has
                # stopped, and somebody's portfolio now points at nothing.
                self.stdout.write(self.style.WARNING(
                    f"  broke: {artefact.title} -- {artefact.link_status_detail}"
                ))
            elif not was_fine and artefact.link_status == Artefact.LinkStatus.OK:
                recovered += 1

        self.stdout.write(self.style.SUCCESS(
            f"Checked {checked}. Newly broken: {broke}. Recovered: {recovered}."
        ))
