"""Phase 0 metric: false-positive rate on the labelled sample corpus."""

from bench.false_positives import main, measure, DEFAULT_CORPUS


def test_default_corpus_meets_phase0_target():
    report = measure(DEFAULT_CORPUS)
    assert report["findings"] > 0
    assert report["false_positive_rate"] < 0.20, report["false_positive_list"]


def test_counts_false_positives_and_misses(tmp_path):
    f = tmp_path / "sample.py"
    f.write_text(
        "import boto3\n"
        "\n"
        "def lambda_handler(event, context):\n"
        "    s3 = boto3.client('s3')\n"                       # real CS-004, left unmarked -> false positive
        "    for k in event['keys']:\n"
        "        s3.delete_object(Bucket='b', Key=k)  # smell: CS-001\n"
        "    return 1  # smell: CS-003\n"                     # marked but not a smell -> false negative
    )
    report = measure([f])
    assert (report["true_positives"], report["false_positives"], report["false_negatives"]) == (1, 1, 1)
    assert report["false_positive_rate"] == 0.5
    assert main([str(f), "--out", str(tmp_path / "r.json")]) == 1      # 50% is above the 20% target
    assert main([str(f), "--max-rate", "0.6", "--out", str(tmp_path / "r.json")]) == 0
