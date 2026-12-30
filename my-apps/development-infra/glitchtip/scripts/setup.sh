#!/bin/sh
set -eu
python manage.py init_database
python manage.py shell < /setup/bootstrap.py
