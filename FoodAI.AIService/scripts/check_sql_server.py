import json
import pyodbc

from app.database.sql_server import connect_sql_server

QUERY = """
SELECT TOP 5 Id, PlaceId, Name, Address, Category
FROM dbo.GeoapifyPlaces
ORDER BY Id
"""


def main() -> int:
    try:
        connection = connect_sql_server()
    except RuntimeError as error:
        print(f"SQL Server check failed: {error}")
        return 1
    except pyodbc.Error as error:
        print(
            "SQL Server connection failed "
            f"({type(error).__name__}). Connection details were not logged."
        )
        return 1

    try:
        cursor = connection.cursor()
        try:
            cursor.execute(QUERY)
            rows = cursor.fetchall()
        finally:
            cursor.close()
    except pyodbc.Error as error:
        print(
            "SQL Server connected, but the SELECT query failed "
            f"({type(error).__name__}). Connection details were not logged."
        )
        return 1
    finally:
        connection.close()

    print(f"SQL Server check succeeded. Rows returned: {len(rows)}")
    for row in rows:
        print(
            json.dumps(
                {
                    "Id": row.Id,
                    "PlaceId": row.PlaceId,
                    "Name": row.Name,
                    "Address": row.Address,
                    "Category": row.Category,
                },
                ensure_ascii=True,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
