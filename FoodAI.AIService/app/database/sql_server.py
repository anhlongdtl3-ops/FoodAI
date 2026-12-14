import pyodbc

from app.config.settings import settings


def _uses_windows_authentication(connection_string: str) -> bool:
    options = {
        key.strip().lower(): value.strip().strip("{}").lower()
        for item in connection_string.split(";")
        if "=" in item
        for key, value in [item.split("=", 1)]
    }

    return (
        options.get("trusted_connection") in {"yes", "true"}
        or options.get("integrated security") in {"sspi", "yes", "true"}
    )


def connect_sql_server() -> pyodbc.Connection:
    """Open SQL Server only when explicitly called, using Windows authentication."""
    connection_string = settings.sqlserver_connection_string.strip()
    if not connection_string:
        raise RuntimeError(
            "SQL Server is not configured. Set SQLSERVER_CONNECTION_STRING "
            "in the environment or private .env file."
        )

    if not _uses_windows_authentication(connection_string):
        raise RuntimeError(
            "SQLSERVER_CONNECTION_STRING must use Windows Authentication "
            "(Trusted_Connection=yes or Integrated Security=SSPI)."
        )

    return pyodbc.connect(connection_string, timeout=10)
