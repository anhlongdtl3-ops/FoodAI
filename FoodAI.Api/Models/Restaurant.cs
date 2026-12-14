namespace FoodAI.Api.Models;

public class Restaurant
{
    public int Id { get; set; }
    public string Name { get; set; } = "";
    public string Address { get; set; } = "";
    public int Price { get; set; }
    public decimal Rating { get; set; }
}