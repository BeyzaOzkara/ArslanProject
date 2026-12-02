import re
from collections import defaultdict

from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from guardian.models import GroupObjectPermission

from ArslanTakipApp.models import Location


class Command(BaseCommand):
    help = "Copy KalipTamYetki location grants to 4500HaricTamYetkiKalip, excluding the 4500 press tree."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show the exclusions and counts without copying.")

    @transaction.atomic
    def handle(self, *args, **options):
        names = ("KalipTamYetki", "4500HaricTamYetkiKalip")
        groups = Group.objects.select_for_update().in_bulk(names, field_name="name")
        for name in names:
            if name not in groups:
                raise CommandError(f"Missing group: {name}")

        locations = {}
        children = defaultdict(list)
        roots = []
        for pk, label, press, parent in Location.objects.values_list(
            "pk", "locationName", "presKodu", "locationRelationID_id"
        ):
            locations[pk] = label
            children[parent].append(pk)
            if re.search(r"(?<!\d)4500(?!\d)", f"{press or ''} {label}"):
                roots.append(pk)
        if not roots:
            raise CommandError("No 4500 location found by press code or name.")

        excluded = set()
        while roots:
            pk = roots.pop()
            if pk not in excluded:
                excluded.add(pk)
                roots.extend(children[pk])
        self.stdout.write("Excluded locations: " + ", ".join(f"{pk} {locations[pk]}" for pk in sorted(excluded)))

        allowed = {str(pk) for pk in locations if pk not in excluded}
        grants = GroupObjectPermission.objects.filter(content_type=ContentType.objects.get_for_model(Location))
        source, target = (groups[name] for name in names)
        required = {
            (pk, perm) for pk, perm in grants.filter(group=source).values_list("object_pk", "permission_id")
            if pk in allowed
        }
        target_grants = grants.filter(group=target).values_list("object_pk", "permission_id")
        existing = set(target_grants)
        missing = required - existing
        excluded_keys = {str(pk) for pk in excluded}
        self.stdout.write(f"Missing grants: {len(missing)}. Existing target grants on excluded locations: "
                          f"{sum(pk in excluded_keys for pk, perm in existing)}.")
        if options["dry_run"]:
            return
        content_type = ContentType.objects.get_for_model(Location)
        GroupObjectPermission.objects.bulk_create([
            GroupObjectPermission(group=target, content_type=content_type, object_pk=pk, permission_id=perm)
            for pk, perm in missing
        ], ignore_conflicts=True)
        if required.difference(target_grants.all()):
            raise CommandError("Verification failed. Rolling back.")
        self.stdout.write(f"Verified {len(required)} source grants across {len({pk for pk, perm in required})} locations.")
