// Azure Functions (.NET): read carts from Cosmos DB (known-good version).
using Microsoft.Azure.Cosmos;
using Microsoft.Azure.Functions.Worker;

public class CartStore
{
    // Created once per worker and reused across invocations.
    private static readonly CosmosClient Cosmos = new CosmosClient(Environment.GetEnvironmentVariable("COSMOS"));
    private static readonly Container Carts = Cosmos.GetContainer("shop", "carts");

    [Function("LoadCarts")]
    public async Task<List<Cart>> LoadCarts(List<string> cartIds, FunctionContext context)
    {
        var items = cartIds.Select(id => (id, new PartitionKey(id))).ToList();
        var result = (await Carts.ReadManyItemsAsync<Cart>(items)).Resource.ToList();
        var recent = Carts.GetItemQueryIterator<Cart>("SELECT * FROM c ORDER BY c._ts DESC");
        while (recent.HasMoreResults)
        {
            result.AddRange(await recent.ReadNextAsync());
        }
        return result;
    }
}
