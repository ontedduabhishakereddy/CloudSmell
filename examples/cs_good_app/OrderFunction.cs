// AWS Lambda (.NET): load orders from DynamoDB and list archived files (known-good version).
using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;
using Amazon.Lambda.Core;
using Amazon.S3;
using Amazon.S3.Model;

public class OrderFunction
{
    private const int BatchGetLimit = 100;
    private static readonly IAmazonDynamoDB Ddb = new AmazonDynamoDBClient(); // created once, reused across warm invocations
    private readonly IAmazonS3 _s3;

    public OrderFunction(IAmazonS3 s3) => _s3 = s3;

    public async Task<int> FunctionHandler(OrderRequest request, ILambdaContext context)
    {
        for (var start = 0; start < request.OrderIds.Count; start += BatchGetLimit)
        {
            var keys = request.OrderIds.Skip(start).Take(BatchGetLimit)
                .Select(id => new Dictionary<string, AttributeValue> { ["id"] = new AttributeValue(id) }).ToList();
            var items = new Dictionary<string, KeysAndAttributes> { ["orders"] = new KeysAndAttributes { Keys = keys } };
            while (items.Count > 0)
            {
                var resp = await Ddb.BatchGetItemAsync(items);
                items = resp.UnprocessedKeys;
            }
        }
        var expired = request.Expired.Select(key => new KeyVersion { Key = key }).ToList();
        if (expired.Count > 0)
        {
            await _s3.DeleteObjectsAsync(new DeleteObjectsRequest { BucketName = "order-archive", Objects = expired });
        }
        var total = 0;
        await foreach (var page in _s3.Paginators.ListObjectsV2(new ListObjectsV2Request { BucketName = "order-archive" }).Responses)
        {
            total += page.KeyCount ?? 0;
        }
        return total;
    }
}
