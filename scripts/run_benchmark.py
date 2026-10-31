"""CLI script to run the 3-Way ChangeRadar Impact Assessment Benchmark."""

import os
import sys

# Ensure project root is in path
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

from app.evaluation.benchmark import BenchmarkRunner


def main():
    print("=" * 80)
    print("ChangeRadar: 3-Way Comparative Evaluation Benchmark (Section 10)")
    print("=" * 80)
    print("Comparing:")
    print("  1. Static dependency analysis only")
    print("  2. Semantic retrieval only")
    print("  3. Hybrid (Static analysis + RAG + LLM + Evidence Validation)\n")

    runner = BenchmarkRunner()
    results = runner.run_benchmark()

    # Print Markdown table
    headers = [
        "Architecture / Pipeline",
        "P@3",
        "P@5",
        "R@3",
        "R@5",
        "Evidence Validity",
        "Unsupported Rate",
        "Latency (ms)",
    ]
    row_fmt = "| {:<32} | {:<5} | {:<5} | {:<5} | {:<5} | {:<17} | {:<16} | {:<12} |"

    print("|" + "|".join(f" {h} " for h in headers) + "|")
    print("|" + "|".join("-" * (len(h) + 2) for h in headers) + "|")

    for r in results:
        print(
            row_fmt.format(
                r.model_name,
                f"{r.precision_at_3:.2f}",
                f"{r.precision_at_5:.2f}",
                f"{r.recall_at_3:.2f}",
                f"{r.recall_at_5:.2f}",
                f"{r.evidence_validity * 100:.1f}%",
                f"{r.unsupported_claim_rate * 100:.1f}%",
                f"{r.avg_latency_ms:.2f} ms",
            )
        )

    print("\nBenchmark completed successfully.")


if __name__ == "__main__":
    main()
