# -*- coding: utf-8 -*-
"""Repair Service Delivery / Service Details links after CodeProj tree moves."""
from django.core.management.base import BaseCommand, CommandError

from services.models import CodeProj, ServiceDeliveryRecord
from services.tree_ops import repair_service_related_links, retarget_all_related_data


class Command(BaseCommand):
    help = "Repair mediator/MagicData links for services moved to a new 9-digit code."

    def add_arguments(self, parser):
        parser.add_argument("--code", help="Repair one current (new) final_code")
        parser.add_argument("--old", help="Old final_code (optional, used with --new)")
        parser.add_argument("--new", help="New final_code (optional, used with --old)")
        parser.add_argument("--dry-run", action="store_true", help="Only list candidate codes")

    def handle(self, *args, **options):
        old = (options.get("old") or "").strip() or None
        new = (options.get("new") or "").strip() or None
        one = (options.get("code") or "").strip() or None
        dry = bool(options.get("dry_run"))

        if old and not new:
            raise CommandError("--old requires --new")
        if new and not old and not one:
            one = new
            new = None

        targets = []
        if old and new:
            targets = [(old, new)]
        elif one:
            targets = [(None, one)]
        else:
            codes = set(
                ServiceDeliveryRecord.objects.values_list("final_code", flat=True).distinct()
            )
            for cp in CodeProj.objects.filter(is_deleted=False).iterator():
                for fname in (
                    "irm_phm_id", "irm_vm_id", "rack_dataset_id", "rackunit_id", "vdi_id",
                    "nr_id", "network_id", "dcim", "prj_sdm_key", "service_description_id", "ipbb_ipam",
                ):
                    if (getattr(cp, fname, None) or "").strip():
                        codes.add(cp.final_code)
                        break
            targets = [(None, c) for c in sorted(codes) if c]

        if not targets:
            self.stdout.write(self.style.WARNING("No candidate service codes found."))
            return

        self.stdout.write("Candidates: %s" % len(targets))
        for old_code, new_code in targets:
            if dry:
                msg = "  would repair %s" % new_code
                if old_code:
                    msg += " (from %s)" % old_code
                self.stdout.write(msg)
                continue
            try:
                if old_code:
                    stats = retarget_all_related_data(old_code, new_code)
                else:
                    stats = repair_service_related_links(new_code)
                total = sum(sum(v.values()) for v in stats.values() if isinstance(v, dict))
                self.stdout.write(
                    self.style.SUCCESS("  repaired %s: %s row(s)  %s" % (new_code, total, stats))
                )
            except Exception as exc:
                self.stderr.write(self.style.ERROR("  failed %s: %s" % (new_code, exc)))
