using FoodAI.Api.Data;
using FoodAI.Api.Dtos;
using FoodAI.Api.Services;
using Microsoft.EntityFrameworkCore;
using Microsoft.Data.SqlClient;
using System.Text.Json;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddHttpClient();
builder.Services.AddHttpClient<IRagChatClient, RagChatClient>((serviceProvider, client) =>
{
    var baseUrl = serviceProvider
        .GetRequiredService<IConfiguration>()["AIService:BaseUrl"];

    if (!Uri.TryCreate(baseUrl, UriKind.Absolute, out var baseAddress) ||
        (baseAddress.Scheme != Uri.UriSchemeHttp &&
         baseAddress.Scheme != Uri.UriSchemeHttps))
    {
        throw new InvalidOperationException(
            "AIService:BaseUrl must be configured as an absolute HTTP or HTTPS URL.");
    }

    client.BaseAddress = baseAddress;
    client.Timeout = TimeSpan.FromSeconds(150);
});
builder.Services.AddHttpClient("Geoapify", client =>
{
    client.Timeout = TimeSpan.FromSeconds(20);
});
builder.Services.AddCors(options =>
{
    options.AddPolicy("ReactLocal", policy =>
    {
        policy
            .WithOrigins("http://localhost:5173", "http://127.0.0.1:5173")
            .AllowAnyHeader()
            .AllowAnyMethod();
    });
});
builder.Services.AddOpenApi();
builder.Services.AddHttpClient("Nominatim", client =>
{
    client.DefaultRequestHeaders.UserAgent.ParseAdd("FoodAI/1.0");
    client.Timeout = TimeSpan.FromSeconds(15);
});
builder.Services.AddDbContext<FoodAIDbContext>(options =>
    options.UseSqlServer(
        builder.Configuration.GetConnectionString("FoodAIDatabase")));

var app = builder.Build();

if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
}

app.UseHttpsRedirection();
app.UseCors("ReactLocal");
app.MapGet("/api/restaurants", async (FoodAIDbContext db) =>
{
    var restaurants = await db.Restaurants.ToListAsync();
    return Results.Ok(restaurants);
});
app.MapGet("/api/restaurants/search", async (
    string? keyword,
    FoodAIDbContext db) =>
{
    var query = db.GeoapifyPlaces
        .Where(r =>
            r.Address != null &&
            r.Address.Contains("Hà Nội"));

    if (!string.IsNullOrWhiteSpace(keyword))
    {
        query = query.Where(r =>
            (r.Name != null && r.Name.Contains(keyword)) ||
            (r.Address != null && r.Address.Contains(keyword)) ||
            (r.Category != null && r.Category.Contains(keyword)));
    }

    var restaurants = await query
        .Select(r => new
        {
            r.Id,
            r.Name,
            r.Address,
            r.Category,
            r.Latitude,
            r.Longitude,
            r.Website
        })
        .Take(100)
        .ToListAsync();

    return Results.Ok(restaurants);
});
app.MapGet("/api/places/search", async (
    string keyword,
    IHttpClientFactory factory) =>
{
    if (string.IsNullOrWhiteSpace(keyword))
    {
        return Results.BadRequest(new
        {
            message = "Vui lòng nhập tên món ăn hoặc quán ăn."
        });
    }

    var query = $"{keyword} restaurant Hanoi Vietnam";

    var url =
        "https://nominatim.openstreetmap.org/search" +
        $"?format=jsonv2&limit=10&countrycodes=vn&addressdetails=1" +
        $"&q={Uri.EscapeDataString(query)}";

    var client = factory.CreateClient("Nominatim");

    try
    {
        var response = await client.GetAsync(url);
        var content = await response.Content.ReadAsStringAsync();

        if (!response.IsSuccessStatusCode)
        {
            return Results.Problem(
                "Không thể lấy dữ liệu từ OpenStreetMap.");
        }

        return Results.Content(content, "application/json");
    }
    catch (HttpRequestException)
    {
        return Results.Problem(
            "Không kết nối được OpenStreetMap.");
    }
    catch (TaskCanceledException)
    {
        return Results.Problem(
            "Tìm kiếm quá thời gian chờ. Vui lòng thử lại.");
    }
});
app.MapGet("/api/places/geoapify-search", async (
    string? keyword,
    IConfiguration config,
    IHttpClientFactory factory) =>
{
    var apiKey = config["Geoapify:ApiKey"];

    if (string.IsNullOrWhiteSpace(apiKey))
    {
        return Results.Problem(
            "Chua cau hinh Geoapify API Key.",
            statusCode: 500);
    }

    var categories = "catering.restaurant,catering.cafe,catering.fast_food";
    var filter = "rect:105.65,20.85,105.95,21.15";

    var url = "https://api.geoapify.com/v2/places" +
              $"?categories={Uri.EscapeDataString(categories)}" +
              $"&filter={Uri.EscapeDataString(filter)}" +
              "&limit=20&lang=vi";

    if (!string.IsNullOrWhiteSpace(keyword))
    {
        url += $"&name={Uri.EscapeDataString(keyword.Trim())}";
    }

    url += $"&apiKey={Uri.EscapeDataString(apiKey)}";

    try
    {
        var client = factory.CreateClient("Geoapify");
        using var response = await client.GetAsync(url);

        if (!response.IsSuccessStatusCode)
        {
            return Results.Problem(
                $"Geoapify loi HTTP {(int)response.StatusCode}.",
                statusCode: 502);
        }

        var json = await response.Content.ReadAsStringAsync();

        using var document = System.Text.Json.JsonDocument.Parse(json);

        var features = document.RootElement.GetProperty("features");

        var places = features.EnumerateArray()
            .Select(feature =>
            {
                var properties = feature.GetProperty("properties");

                return new
                {
                    id = properties.TryGetProperty("place_id", out var id)
                        ? id.GetString()
                        : null,

                    name = properties.TryGetProperty("name", out var name)
                        ? name.GetString()
                        : null,

                    address = properties.TryGetProperty("formatted", out var address)
                        ? address.GetString()
                        : null,

                    lat = properties.TryGetProperty("lat", out var lat)
                        ? lat.GetDouble()
                        : 0,

                    lon = properties.TryGetProperty("lon", out var lon)
                        ? lon.GetDouble()
                        : 0
                };
            })
            .Where(p =>
    p.lat != 0 &&
    p.lon != 0 &&
    !string.IsNullOrWhiteSpace(p.address) &&
    p.address.Contains("Hà Nội", StringComparison.OrdinalIgnoreCase))
.ToList();

        return Results.Ok(places);
    }
    catch (TaskCanceledException)
    {
        return Results.Problem(
            "Geoapify phan hoi qua cham.",
            statusCode: 504);
    }
    catch (HttpRequestException)
    {
        return Results.Problem(
            "Khong ket noi duoc Geoapify.",
            statusCode: 502);
    }
});

app.MapPost("/api/admin/geoapify/import", async (
    IConfiguration config,
    IHttpClientFactory factory) =>
{
    var apiKey = config["Geoapify:ApiKey"];
    var connectionString =
        config.GetConnectionString("FoodAIDatabase");

    if (string.IsNullOrWhiteSpace(apiKey))
    {
        return Results.Problem(
            "Chưa cấu hình Geoapify API Key.",
            statusCode: 500);
    }

    if (string.IsNullOrWhiteSpace(connectionString))
    {
        return Results.Problem(
            "Chưa cấu hình kết nối SQL Server.",
            statusCode: 500);
    }

    try
    {
        await using var connection =
            new SqlConnection(connectionString);

        await connection.OpenAsync();

        var createTableSql = @"
        IF OBJECT_ID('dbo.GeoapifyPlaces', 'U') IS NULL
        BEGIN
            CREATE TABLE dbo.GeoapifyPlaces
            (
                Id INT IDENTITY(1,1) PRIMARY KEY,
                PlaceId NVARCHAR(250) NOT NULL UNIQUE,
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

        await using (var command =
            new SqlCommand(createTableSql, connection))
        {
            await command.ExecuteNonQueryAsync();
        }

        var client = factory.CreateClient("Geoapify");

        var inserted = 0;
        var updated = 0;
        var skipped = 0;
        var total = 0;

        const int limit = 500;
        const int maxResults = 2000;

        for (var offset = 0; offset < maxResults; offset += limit)
        {
            var url =
                "https://api.geoapify.com/v2/places" +
                "?categories=catering" +
                "&filter=rect:105.3,20.55,106.0,21.45" +
                $"&limit={limit}" +
                $"&offset={offset}" +
                "&lang=vi" +
                $"&apiKey={Uri.EscapeDataString(apiKey)}";

            using var response = await client.GetAsync(url);

            if (!response.IsSuccessStatusCode)
            {
                var errorBody =
                    await response.Content.ReadAsStringAsync();

                return Results.Problem(
                    $"Geoapify trả về HTTP {(int)response.StatusCode}: {errorBody}",
                    statusCode: 502);
            }

            var json = await response.Content.ReadAsStringAsync();

            using var document = JsonDocument.Parse(json);

            if (!document.RootElement.TryGetProperty(
                "features", out var features))
            {
                break;
            }

            var featureCount = features.GetArrayLength();

            if (featureCount == 0)
            {
                break;
            }

            foreach (var feature in features.EnumerateArray())
            {
                var properties = feature.GetProperty("properties");

                string? GetString(string property)
                {
                    return properties.TryGetProperty(
                        property, out var value) &&
                        value.ValueKind == JsonValueKind.String
                            ? value.GetString()
                            : null;
                }

                if (!properties.TryGetProperty(
                    "place_id", out var placeIdElement))
                {
                    skipped++;
                    continue;
                }

                var placeId = placeIdElement.GetString();

                if (string.IsNullOrWhiteSpace(placeId))
                {
                    skipped++;
                    continue;
                }

                if (!properties.TryGetProperty("lat", out var latElement) ||
                    !properties.TryGetProperty("lon", out var lonElement) ||
                    !latElement.TryGetDouble(out var lat) ||
                    !lonElement.TryGetDouble(out var lon))
                {
                    skipped++;
                    continue;
                }

                var name = GetString("name");   
                var address = GetString("formatted");
                var category = properties.TryGetProperty(
    "categories", out var categoriesElement)
    && categoriesElement.ValueKind == JsonValueKind.Array
        ? string.Join(", ", categoriesElement
            .EnumerateArray()
            .Select(x => x.GetString())
            .Where(x => !string.IsNullOrWhiteSpace(x)))
        : null;
                var website = GetString("website");
                var openingHours = GetString("opening_hours");

        var insertSql = @"
IF EXISTS (
    SELECT 1 FROM dbo.GeoapifyPlaces
    WHERE PlaceId = @PlaceId
)
BEGIN
    UPDATE dbo.GeoapifyPlaces
    SET
        Name = COALESCE(NULLIF(@Name, ''), Name),
        Address = COALESCE(NULLIF(@Address, ''), Address),
        Category = COALESCE(NULLIF(@Category, ''), Category),
        Website = COALESCE(NULLIF(@Website, ''), Website),
        OpeningHours = COALESCE(NULLIF(@OpeningHours, ''), OpeningHours)
    WHERE PlaceId = @PlaceId;

    SELECT 2;
END
ELSE
BEGIN
    INSERT INTO dbo.GeoapifyPlaces
    (
        PlaceId, Name, Address, Category,
        Latitude, Longitude, Website, OpeningHours
    )
    VALUES
    (
        @PlaceId, @Name, @Address, @Category,
        @Latitude, @Longitude, @Website, @OpeningHours
    );

    SELECT 1;
END";

                await using var insertCommand =
                    new SqlCommand(insertSql, connection);

                insertCommand.Parameters.AddWithValue(
                    "@PlaceId", placeId);

                insertCommand.Parameters.AddWithValue(
                    "@Name", (object?)name ?? DBNull.Value);

                insertCommand.Parameters.AddWithValue(
                    "@Address", (object?)address ?? DBNull.Value);

                insertCommand.Parameters.AddWithValue(
                    "@Category", (object?)category ?? DBNull.Value);

                insertCommand.Parameters.AddWithValue(
                    "@Latitude", lat);

                insertCommand.Parameters.AddWithValue(
                    "@Longitude", lon);

                insertCommand.Parameters.AddWithValue(
                    "@Website", (object?)website ?? DBNull.Value);

                insertCommand.Parameters.AddWithValue(
                    "@OpeningHours", (object?)openingHours ?? DBNull.Value);

                var result = Convert.ToInt32(
    await insertCommand.ExecuteScalarAsync());

if (result == 1)
    inserted++;
else if (result == 2)
    updated++;
else
    skipped++;
            }

            if (featureCount < limit)
                break;
        }

       return Results.Ok(new
{
    message = "Thu thập và cập nhật dữ liệu hoàn tất.",
    total,
    inserted,
    updated,
    skipped
});
    }
    catch (TaskCanceledException)
    {
        return Results.Problem(
            "Yêu cầu Geoapify quá thời gian chờ.",
            statusCode: 504);
    }
    catch (Exception ex)
    {
        return Results.Problem(
            $"Lỗi khi thu thập dữ liệu: {ex.Message}",
            statusCode: 500);
    }
});

app.MapPost("/api/chat/rag", async (
    RagChatRequestDto request,
    IRagChatClient ragChatClient,
    CancellationToken cancellationToken) =>
{
    if (string.IsNullOrWhiteSpace(request.Question) ||
        request.Question.Length > 8000)
    {
        return Results.ValidationProblem(new Dictionary<string, string[]>
        {
            ["question"] =
            [
                "Câu hỏi không được để trống và tối đa 8000 ký tự."
            ]
        });
    }

    try
    {
        var response = await ragChatClient.SendAsync(
            new RagChatRequestDto
            {
                Question = request.Question.Trim(),
                ConversationState = request.ConversationState
            },
            cancellationToken);

        return Results.Ok(response);
    }
    catch (RagAiUnavailableException)
    {
        return Results.Problem(
            title: "AI Service hiện không khả dụng.",
            statusCode: StatusCodes.Status503ServiceUnavailable);
    }
    catch (RagAiTimeoutException)
    {
        return Results.Problem(
            title: "AI Service không phản hồi trong thời gian cho phép.",
            statusCode: StatusCodes.Status504GatewayTimeout);
    }
    catch (RagAiUpstreamException)
    {
        return Results.Problem(
            title: "AI Service không thể xử lý yêu cầu.",
            statusCode: StatusCodes.Status502BadGateway);
    }
    catch (RagAiInvalidResponseException)
    {
        return Results.Problem(
            title: "AI Service trả về dữ liệu không hợp lệ.",
            statusCode: StatusCodes.Status502BadGateway);
    }
})
    .WithName("ChatWithRag")
    .WithTags("Chat")
    .Produces<RagChatResponseDto>(StatusCodes.Status200OK)
    .ProducesValidationProblem(StatusCodes.Status400BadRequest)
    .ProducesProblem(StatusCodes.Status502BadGateway)
    .ProducesProblem(StatusCodes.Status503ServiceUnavailable)
    .ProducesProblem(StatusCodes.Status504GatewayTimeout);

app.Run();