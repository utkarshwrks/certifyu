"""WSGI entry point (Vercel and other hosts look for `app` here). For local use run:  python run.py"""
from distributor import create_app

app = create_app()
