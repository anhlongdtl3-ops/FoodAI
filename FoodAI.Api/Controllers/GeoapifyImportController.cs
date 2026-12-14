
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using System.Text.Json;

namespace FoodAI.Api.Controllers
{
    [ApiController]
    [Route("api/admin/geoapify")]
    public class GeoapifyImportController : ControllerBase
    {
        private readonly IConfiguration _configuration;
        private readonly IHttpClientFactory _httpClientFactory;

        public GeoapifyImportController(
            IConfiguration configuration,
            IHttpClientFactory httpClientFactory)
        {
            _configuration = configuration;
            _httpClientFactory = httpClientFactory;
        }

        [HttpPost("import")]
        public async Task<IActionResult> ImportPlaces()
        {
            string? apiKey = _configuration["Geoapify:ApiKey"];

            string? connectionString =
                _configuration.GetConnectionString("DefaultConnection");

            if (string.IsNullOrWhiteSpace(apiKey))
            {
                return BadRequest(new
                {
                    message = "Chưa cấu hình Geoapify API Key."
                });
            }

            if (string.IsNullOrWhiteSpace(connectionString))
            {
                return BadRequest(new
                {
                    message = "Chưa cấu hình SQL Server."
                });
            }

            int inserted = 0;
            int skipped = 0;
            int total = 0;

            try
            {
                using var connection = new SqlConnection(connectionString);
                await connection.OpenAsync();

                string createTableSql = @"
                    IF OBJECT_ID('dbo.GeoapifyPlaces', 'U') IS NULL
                    BEGIN
                        CREATE TABLE dbo.GeoapifyPlaces (
                            Id INT IDENTITY(1,1) PRIMARY KEY,
                            PlaceId NVARCHAR(150) NOT NULL UNIQUE,
                            Name NVARCHAR(300) NULL,
                            Address NVARCHAR(500) NULL,
                            Category NVARCHAR(500) NULL,
                            Latitude FLOAT NOT NULL,
                            Longitude FLOAT NOT NULL,
                            Website NVARCHAR(500) NULL,
                            OpeningHours NVARCHAR(300) NULL,
                            Source NVARCHAR(50) NOT NULL DEFAULT 'Geoapify',
                            ImportedAt DATETIME2 NOT NULL DEFAULT GETDATE()
                        );
                    END";

                using (var createCommand =
                    new SqlCommand(createTableSql, connection))
                {
                    await createCommand.ExecuteNonQueryAsync();
                }

                var client = _httpClientFactory.CreateClient();

                const int limit = 500;
                const int maxResults = 2000;

                for (int offset = 0; offset < maxResults; offset += limit)
                {
                    string filter =
                        "rect:105.3,20.55,106.0,21.45";

                    string url =
                        "https://api.geoapify.com/v2/places" +
                        "?categories=catering" +
                        "&filter=" + Uri.EscapeDataString(filter) +
                        "&limit=" + limit +
                        "&offset=" + offset +
                        "&lang=vi" +
                        "&apiKey=" + Uri.EscapeDataString(apiKey);

                    using var response = await client.GetAsync(url);

                    if (!response.IsSuccessStatusCode)
                    {
                        string errorBody =
                            await response.Content.ReadAsStringAsync();

                        return StatusCode(
                            (int)response.StatusCode,
                            new
                            {
                                message = "Geoapify trả về lỗi.",
                                detail = errorBody,
                                inserted,
                                skipped
                            }
                        );
                    }

                    string json =
                        await response.Content.ReadAsStringAsync();

                    using JsonDocument document =
                        JsonDocument.Parse(json);

                    if (!document.RootElement.TryGetProperty(
                        "features", out JsonElement features))
                    {
                        break;
                    }

                    int pageCount = 0;

                    foreach (JsonElement feature in features.EnumerateArray())
                    {
                        pageCount++;
                        total++;

                        if (!feature.TryGetProperty(
                            "properties", out JsonElement properties))
                        {
                            skipped++;
                            continue;
                        }

                        string? placeId = GetString(properties, "place_id");

                        if (string.IsNullOrWhiteSpace(placeId))
                        {
                            skipped++;
                            continue;
                        }

                        string? name = GetString(properties, "name");
                        string? address = GetString(properties, "formatted");

                        if (string.IsNullOrWhiteSpace(address))
                        {
                            address = GetString(properties, "address_line1");
                        }

                        string? category = null;

                        if (properties.TryGetProperty(
                            "categories", out JsonElement categories) &&
                            categories.ValueKind == JsonValueKind.Array)
                        {
                            category = string.Join(
                                ", ",
                                categories.EnumerateArray()
                                    .Select(x => x.GetString())
                                    .Where(x => !string.IsNullOrWhiteSpace(x))
                            );
                        }

                        if (!TryGetDouble(properties, "lat", out double lat) ||
                            !TryGetDouble(properties, "lon", out double lon))
                        {
                            skipped++;
                            continue;
                        }

                        string? website = GetString(properties, "website");
                        string? openingHours =
                            GetString(properties, "opening_hours");

                        string insertSql = @"
                            IF NOT EXISTS (
                                SELECT 1
                                FROM dbo.GeoapifyPlaces
                                WHERE PlaceId = @PlaceId
                            )
                            BEGIN
                                INSERT INTO dbo.GeoapifyPlaces
                                (
                                    PlaceId,
                                    Name,
                                    Address,
                                    Category,
                                    Latitude,
                                    Longitude,
                                    Website,
                                    OpeningHours
                                )
                                VALUES
                                (
                                    @PlaceId,
                                    @Name,
                                    @Address,
                                    @Category,
                                    @Latitude,
                                    @Longitude,
                                    @Website,
                                    @OpeningHours
                                );

                                SELECT 1;
                            END
                            ELSE
                            BEGIN
                                SELECT 0;
                            END";

                        using var command =
                            new SqlCommand(insertSql, connection);

                        command.Parameters.AddWithValue("@PlaceId", placeId);
                        command.Parameters.AddWithValue(
                            "@Name", (object?)name ?? DBNull.Value);
                        command.Parameters.AddWithValue(
                            "@Address", (object?)address ?? DBNull.Value);
                        command.Parameters.AddWithValue(
                            "@Category", (object?)category ?? DBNull.Value);
                        command.Parameters.AddWithValue("@Latitude", lat);
                        command.Parameters.AddWithValue("@Longitude", lon);
                        command.Parameters.AddWithValue(
                            "@Website", (object?)website ?? DBNull.Value);
                        command.Parameters.AddWithValue(
                            "@OpeningHours",
                            (object?)openingHours ?? DBNull.Value);

                        int result = Convert.ToInt32(
                            await command.ExecuteScalarAsync());

                        if (result == 1)
                        {
                            inserted++;
                        }
                        else
                        {
                            skipped++;
                        }
                    }

                    if (pageCount < limit)
                    {
                        break;
                    }
                }

                return Ok(new
                {
                    message = "Hoàn thành thu thập dữ liệu.",
                    total,
                    inserted,
                    skipped
                });
            }
            catch (Exception ex)
            {
                return StatusCode(500, new
                {
                    message = "Có lỗi khi thu thập dữ liệu.",
                    detail = ex.Message,
                    inserted,
                    skipped
                });
            }
        }

        private static string? GetString(
            JsonElement element,
            string propertyName)
        {
            if (!element.TryGetProperty(
                propertyName, out JsonElement value))
            {
                return null;
            }

            return value.ValueKind == JsonValueKind.String
                ? value.GetString()
                : null;
        }

        private static bool TryGetDouble(
            JsonElement element,
            string propertyName,
            out double result)
        {
            result = 0;

            return element.TryGetProperty(
                propertyName, out JsonElement value) &&
                value.TryGetDouble(out result);
        }
    }
}
