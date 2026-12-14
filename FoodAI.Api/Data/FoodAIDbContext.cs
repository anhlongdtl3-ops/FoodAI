using FoodAI.Api.Models;
using Microsoft.EntityFrameworkCore;

namespace FoodAI.Api.Data;

public class FoodAIDbContext : DbContext
{
    public FoodAIDbContext(DbContextOptions<FoodAIDbContext> options)
        : base(options)
    {
    }

    public DbSet<Restaurant> Restaurants => Set<Restaurant>();
    public DbSet<GeoapifyPlace> GeoapifyPlaces { get; set; }
}