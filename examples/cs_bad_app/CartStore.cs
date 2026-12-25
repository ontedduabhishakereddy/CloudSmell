// Azure Functions (.NET): read carts from Cosmos DB (known-bad version).
using Microsoft.Azure.Cosmos;
using Microsoft.Azure.Functions.Worker;

public class CartStore
{
    [Function("LoadCarts")]
    public async Task<List<Cart>> LoadCarts(List<string> cartIds, FunctionContext context)
    {
        var cosmos = new CosmosClient(Environment.GetEnvironmentVariable("COSMOS")); // smell: CS-004
        var carts = cosmos.GetContainer("shop", "carts");
        var result = new List<Cart>();
        foreach (var id in cartIds)
        {
            result.Add((await carts.ReadItemAsync<Cart>(id, new PartitionKey(id))).Resource); // smell: CS-001
        }
        var recent = carts.GetItemQueryIterator<Cart>("SELECT * FROM c ORDER BY c._ts DESC");
        result.AddRange(await recent.ReadNextAsync()); // smell: CS-003
        return result;
    }
}
