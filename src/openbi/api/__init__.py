"""The explicit application factory is owned by application."""
from .app import create_app, ApplicationDependencies

__all__ = ['create_app', 'ApplicationDependencies']
