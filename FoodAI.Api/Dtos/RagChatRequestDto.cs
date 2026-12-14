using System.Text.Json.Serialization;

namespace FoodAI.Api.Dtos;

public sealed class RagChatRequestDto
{
    [JsonPropertyName("question")]
    public required string Question { get; init; }

    [JsonPropertyName("conversation_state")]
    public RagChatConversationStateDto? ConversationState { get; init; }
}

public sealed class RagChatConversationStateDto
{
    [JsonPropertyName("food_item")]
    public string? FoodItem { get; init; }

    [JsonPropertyName("requested_count")]
    public int RequestedCount { get; init; } = 5;

    [JsonPropertyName("awaiting_food_item")]
    public bool AwaitingFoodItem { get; init; }
}
