// AWS Lambda (.NET): load orders from DynamoDB and list archived files (known-bad version).
using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;
using Amazon.Lambda.Core;
using Amazon.S3;
using Amazon.S3.Model;

public class OrderFunction
{
    private readonly IAmazonS3 _s3;

    public OrderFunction(IAmazonS3 s3) => _s3 = s3;

    public async Task<int> FunctionHandler(OrderRequest request, ILambdaContext context)
    {
        var ddb = new AmazonDynamoDBClient(); // smell: CS-004
        foreach (var id in request.OrderIds)
        {
            await ddb.GetItemAsync("orders", new Dictionary<string, AttributeValue> { ["id"] = new AttributeValue(id) }); // smell: CS-001
        }
        await Task.WhenAll(request.Expired.Select(key => _s3.DeleteObjectAsync("order-archive", key))); // smell: CS-001
        var listing = await _s3.ListObjectsV2Async(new ListObjectsV2Request { BucketName = "order-archive" }); // smell: CS-003
        return listing.KeyCount;
    }
}
