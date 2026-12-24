"""Drive the real terminal entry point with explicit synthetic user commands."""

import subprocess
import sys
import tempfile
from pathlib import Path

from moodstream.experiment import Experiment, load_experiment_catalog


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    commands = [
        "compare",  # neutral Surprise comparison; preview only
        "select topic astronomy", "recommend", "choose 1", "feedback like", "feedback complete", "release",
        "select topic jazz", "recommend", "choose 1", "feedback dislike", "feedback skip 10", "release",
        "profile", "select surprise", "compare",
        "select category education", "recommend", "queue", "exit",
    ]
    print("SCRIPTED SYNTHETIC INPUT (not real-world quality validation):")
    print("\n".join(commands))
    with tempfile.TemporaryDirectory(prefix="moodstream-experiment-") as directory:
        events = Path(directory) / "experiment-events.jsonl"
        result = subprocess.run(
            [sys.executable, "-m", "moodstream.experiment_cli", "--seed", "42", "--events", str(events)],
            input="\n".join(commands) + "\n", text=True, capture_output=True, cwd=root, check=True,
        )
        print(result.stdout)
        if result.stderr:
            print(result.stderr)
        assert "Error:" not in result.stdout
        data = load_experiment_catalog(root / "fixtures/experiment_catalog.json")
        runner = Experiment(data, events, seed=42)
        assert len(runner.events) == 6  # two starts, like/complete, dislike/skip
        assert len(runner.profile.attempts) == 2
        assert runner.profile.topic_affinities["astronomy"].score == 1
        assert runner.profile.topic_affinities["jazz"].score == -1
        assert runner.compare().personalized[0].video.topics == ("astronomy",)
        runner.select(category_id="education")
        assert all(r.video.category_ids[0] in data.catalog.descendants("education")
                   for r in runner.generate())
        print("Verified: exactly six entered events; two explicitly closed attempts; astronomy positive, jazz negative; "
              "changed Surprise ranking; Education constraint preserved. Temporary history cleaned up.")


if __name__ == "__main__":
    main()
