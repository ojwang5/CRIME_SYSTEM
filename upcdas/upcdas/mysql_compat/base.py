"""MySQL DatabaseWrapper override that uses the MariaDB-compatible features."""
from django.db.backends.mysql.base import DatabaseWrapper as MySQLDatabaseWrapper

from .features import MariaDBCompatFeatures


class DatabaseWrapper(MySQLDatabaseWrapper):
    """MySQL backend that tolerates MariaDB 10.4 (XAMPP default)."""

    features_class = MariaDBCompatFeatures
