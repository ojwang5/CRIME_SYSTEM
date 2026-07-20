#!/bin/bash
set -e
cd /home/runner/workspace/upcdas

# Run migrations
python manage.py migrate --noinput

# Collect static files
python manage.py collectstatic --noinput --clear 2>/dev/null || true

# Seed data if no regions exist
python manage.py seed_data --cases 300 2>/dev/null || echo "Seeding skipped (data exists)"

# Start server on PORT
exec python manage.py runserver 0.0.0.0:${PORT:-8000}
