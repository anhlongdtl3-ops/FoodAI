using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using FoodAI.Api.Dtos;

namespace FoodAI.Api.Services;

public interface IRagChatClient
{
    Task<RagChatResponseDto> SendAsync(
        RagChatRequestDto request,
        CancellationToken cancellationToken);
}

public sealed class RagChatClient(HttpClient httpClient) : IRagChatClient
{
    public async Task<RagChatResponseDto> SendAsync(
        RagChatRequestDto request,
        CancellationToken cancellationToken)
    {
        HttpResponseMessage response;

        try
        {
            response = await httpClient.PostAsJsonAsync(
                "api/v1/chat/rag",
                request,
                cancellationToken);
        }
        catch (OperationCanceledException exception)
            when (!cancellationToken.IsCancellationRequested)
        {
            throw new RagAiTimeoutException(exception);
        }
        catch (HttpRequestException exception)
        {
            throw new RagAiUnavailableException(exception);
        }

        using (response)
        {
            if (!response.IsSuccessStatusCode)
            {
                throw new RagAiUpstreamException(response.StatusCode);
            }

            RagChatResponseDto? result;

            try
            {
                result = await response.Content.ReadFromJsonAsync<RagChatResponseDto>(
                    cancellationToken: cancellationToken);
            }
            catch (JsonException exception)
            {
                throw new RagAiInvalidResponseException(exception);
            }
            catch (HttpRequestException exception)
            {
                throw new RagAiUnavailableException(exception);
            }
            catch (OperationCanceledException exception)
                when (!cancellationToken.IsCancellationRequested)
            {
                throw new RagAiTimeoutException(exception);
            }

            if (result is null || !IsValidResponse(result))
            {
                throw new RagAiInvalidResponseException();
            }

            return result;
        }
    }

    private static bool IsValidResponse(RagChatResponseDto? response)
    {
        return response is not null &&
            response.Question is not null &&
            response.Answer is not null &&
            response.RetrievedPlaces is not null &&
            double.IsFinite(response.SearchTimeMs) &&
            double.IsFinite(response.GenerationTimeMs) &&
            double.IsFinite(response.TotalTimeMs) &&
            response.RetrievedPlaces.All(place =>
                place is not null &&
                place.PlaceId is not null &&
                place.Name is not null &&
                place.Address is not null &&
                double.IsFinite(place.Distance) &&
                (place.Latitude is null || double.IsFinite(place.Latitude.Value)) &&
                (place.Longitude is null || double.IsFinite(place.Longitude.Value)));
    }
}

public sealed class RagAiUnavailableException(Exception innerException)
    : Exception("The AI service could not be reached.", innerException);

public sealed class RagAiTimeoutException(Exception innerException)
    : Exception("The AI service request timed out.", innerException);

public sealed class RagAiUpstreamException(HttpStatusCode statusCode)
    : Exception("The AI service returned an unsuccessful status code.")
{
    public HttpStatusCode StatusCode { get; } = statusCode;
}

public sealed class RagAiInvalidResponseException : Exception
{
    public RagAiInvalidResponseException()
        : base("The AI service returned an invalid response.")
    {
    }

    public RagAiInvalidResponseException(Exception innerException)
        : base("The AI service returned an invalid response.", innerException)
    {
    }
}
