"""Apply Handly's migrations and create the initial hosted admin account."""

import argparse
import getpass
import json
import os
from pathlib import Path
import secrets

import django
from django.core.management import call_command
from django.db import connection
from dotenv import dotenv_values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets-file",
        type=Path,
        default=Path(__file__).resolve().parent / "handly-cloudflare" / ".env.production",
        help="Private Wrangler secrets file. Existing values are preserved.",
    )
    parser.add_argument(
        "--migrate-only",
        action="store_true",
        help="Verify the database and apply migrations without creating an administrator.",
    )
    args = parser.parse_args()

    saved = dotenv_values(args.secrets_file, interpolate=False)
    database_url = saved.get("DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not database_url:
        database_url = getpass.getpass("Hosted PostgreSQL connection URL (hidden): ").strip()
    if not database_url.startswith(("postgresql://", "postgres://")):
        parser.error("Use the PostgreSQL connection URL from your database provider.")

    secret_key = saved.get("SECRET_KEY") or secrets.token_urlsafe(64)
    os.environ.update(
        DJANGO_SETTINGS_MODULE="sign_language_learning_web_app.settings",
        DJANGO_ENV="production",
        DJANGO_ALLOWED_HOSTS="localhost",
        DATABASE_URL=database_url,
        SECRET_KEY=secret_key,
    )
    django.setup()
    if connection.vendor != "postgresql":
        parser.error("This command requires PostgreSQL.")

    connection.ensure_connection()
    print(f"Connected to PostgreSQL at {connection.settings_dict['HOST']}/{connection.settings_dict['NAME']}.")
    call_command("migrate", interactive=False)
    call_command("migrate", check_unapplied=True, interactive=False)

    missing = {
        name: value
        for name, value in {"DATABASE_URL": database_url, "SECRET_KEY": secret_key}.items()
        if not saved.get(name)
    }
    if missing:
        with args.secrets_file.open("a", encoding="utf-8") as config:
            for name, value in missing.items():
                config.write(f"\n{name}={json.dumps(value)}\n")
        print(f"Saved the Cloudflare secrets in {args.secrets_file}.")

    if not args.migrate_only:
        call_command("createsuperuser")


if __name__ == "__main__":
    main()
