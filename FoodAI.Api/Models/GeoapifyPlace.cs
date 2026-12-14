namespace FoodAI.Api.Models;

public class GeoapifyPlace
{
    public int Id { get; set; }

    public string PlaceId { get; set; } = "";

    public string? Name { get; set; }

    public string? Address { get; set; }

    public string? Category { get; set; }

    public double Latitude { get; set; }

    public double Longitude { get; set; }

    public string? Website { get; set; }

    public string? OpeningHours { get; set; }

    public string? Source { get; set; }

    public DateTime ImportedAt { get; set; }
}