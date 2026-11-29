"""ORM-level write protection for models backed by the original employees database.

This is the third layer of protection (after MySQL privileges and the
READ ONLY session): any attempt to save, update or delete HR data through
Django raises ReadOnlyModelError before a query is sent.
"""

from django.conf import settings
from django.db import models


class ReadOnlyModelError(RuntimeError):
    """Raised when code tries to modify the read-only employees data."""


def _guard(what):
    if not getattr(settings, "HR_DATA_WRITABLE", False):
        raise ReadOnlyModelError(
            f"{what} refused: the employees database is read-only for BluePortal."
        )


class ReadOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        _guard("QuerySet.update()")
        return super().update(**kwargs)

    def delete(self):
        _guard("QuerySet.delete()")
        return super().delete()

    def bulk_create(self, objs, *args, **kwargs):
        _guard("QuerySet.bulk_create()")
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, fields, *args, **kwargs):
        _guard("QuerySet.bulk_update()")
        return super().bulk_update(objs, fields, *args, **kwargs)

    def update_or_create(self, *args, **kwargs):
        _guard("QuerySet.update_or_create()")
        return super().update_or_create(*args, **kwargs)


class ReadOnlyModel(models.Model):
    objects = ReadOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        _guard(f"Saving {type(self).__name__}")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _guard(f"Deleting {type(self).__name__}")
        return super().delete(*args, **kwargs)
