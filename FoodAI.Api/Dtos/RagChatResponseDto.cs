using System.Text.Json.Serialization;

namespace FoodAI.Api.Dtos;

public sealed class RagChatResponseDto
{
    [JsonPropertyName("question")]
    public required string Question { get; init; }

    [JsonPropertyName("answer")]
    public required string Answer { get; init; }

    [JsonPropertyName("retrieved_places")]
    public required List<RetrievedPlaceDto> RetrievedPlaces { get; init; }

    [JsonPropertyName("search_time_ms")]
    public required double SearchTimeMs { get; init; }

    [JsonPropertyName("generation_time_ms")]
    public required double GenerationTimeMs { get; init; }

    [JsonPropertyName("total_time_ms")]
    public required double TotalTimeMs { get; init; }

    [JsonPropertyName("conversation_state")]
    [JsonIgnore(Condition = JsonIgnoreCondition.Never)]
    public RagChatConversationStateDto? ConversationState { get; init; }
}

public sealed class RetrievedPlaceDto
{
    [JsonPropertyName("Id")]
    public required int Id { get; init; }

    [JsonPropertyName("PlaceId")]
    public required string PlaceId { get; init; }

    [JsonPropertyName("Name")]
    public required string Name { get; init; }

    [JsonPropertyName("Address")]
    public required string Address { get; init; }

    [JsonPropertyName("Category")]
    public required string? Category { get; init; }

    [JsonPropertyName("Latitude")]
    public required double? Latitude { get; init; }

    [JsonPropertyName("Longitude")]
    public required double? Longitude { get; init; }

    [JsonPropertyName("OpeningHours")]
    public required string? OpeningHours { get; init; }

    [JsonPropertyName("distance")]
    public required double Distance { get; init; }
}
