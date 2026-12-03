import os
import time

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "upcdas.settings")

import django  # noqa: E402

django.setup()

from accounts.models import User  # noqa: E402
from django.test import Client  # noqa: E402

c = Client()
c.force_login(User.objects.get(username="admin"))
urls = [
    "/crimes/map/",
    "/crimes/cases/",
    "/analytics/dashboard/",
    "/analytics/trends/",
    "/analytics/districts/",
    "/intelligence/",
    "/intelligence/cases/",
    "/intelligence/hotspots/",
    "/intelligence/patrol/",
    "/intelligence/offenders/",
    "/intelligence/alerts/",
    "/intelligence/links/",
]
for url in urls:
    started = time.time()
    try:
        response = c.get(url)
        print(f"{response.status_code} {time.time() - started:7.2f}s {len(response.content):>9} {url}")
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR {time.time() - started:7.2f}s {url}: {type(exc).__name__}: {exc}")
