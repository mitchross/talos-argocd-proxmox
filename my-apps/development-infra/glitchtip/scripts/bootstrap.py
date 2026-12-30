"""Seed one private organization and its RadarNG ingest project on first boot."""

import os

from allauth.account.models import EmailAddress
from django.core.management.color import no_style
from django.db import connection, transaction

from apps.api_tokens.models import APIToken
from apps.organizations_ext.models import Organization
from apps.projects.models import Project, ProjectKey
from apps.teams.models import Team
from apps.users.models import User


@transaction.atomic
def bootstrap():
    email = os.environ["ADMIN_EMAIL"]
    user = User.objects.filter(email=email).first()
    if not user:
        user = User.objects.create_superuser(email=email, password=os.environ["ADMIN_PASSWORD"])
        EmailAddress.objects.create(user=user, email=email, primary=True, verified=True)
    org, _ = Organization.objects.get_or_create(slug="homelab", defaults={"name": "Homelab"})
    if not org.users.filter(pk=user.pk).exists():
        org.add_user(user)
    project, created = Project.objects.get_or_create(
        organization=org,
        slug="radar-ng",
        defaults={
            "id": 1,
            "name": "Radar NG",
            "scrub_ip_addresses": True,
            "scrub_config": {
                "enabled": True,
                "scrub_emails": True,
                "sensitive_keys": ["ip_address", "latitude", "longitude", "lat", "lon", "location"],
            },
        },
    )
    if project.pk != 1 or project.slug != "radar-ng":
        raise RuntimeError("Check the RadarNG project ID before enabling the envelope route")
    if created:
        # Explicit IDs skip automatic key creation and must advance the Postgres sequence.
        with connection.cursor() as cursor:
            for statement in connection.ops.sequence_reset_sql(no_style(), [Project]):
                cursor.execute(statement)
        ProjectKey.objects.create(
            project=project,
            public_key="a8101ee4598b4275a52ae2c0c8985949", rate_limit_count=120, rate_limit_window=60
        )
    team, _ = Team.objects.get_or_create(organization=org, slug="radar-ng")
    team.members.add(org.organization_users.get(user=user))
    team.projects.add(project)
    token, created = APIToken.objects.get_or_create(
        user=user, label="RadarNG symbols", defaults={"token": os.environ["UPLOAD_TOKEN"]}
    )
    if created:
        token.add_permissions(["project:releases", "project:read", "org:read"])


bootstrap()
