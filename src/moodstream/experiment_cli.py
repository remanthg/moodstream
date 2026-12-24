"""Terminal-only recommendation experiment. No real playback or network access."""

import argparse
import random
import shlex
from pathlib import Path
from typing import Callable

from moodstream.experiment import Experiment, load_experiment_catalog
from moodstream.profiles_cli import summary
from moodstream.ranking import PersonalizedRecommendation


HELP = """Commands:
  list                            Show category IDs and available topics
  select category ID [TOPIC]      Focus on a category/subcategory, optionally topic
  select topic TOPIC              Focus on an exact topic
  select surprise                 Surprise Me across all domains
  recommend [personalized|random] Generate five and add them to the queue
  compare                         Preview both algorithms on exactly the same pool
  queue                           Show queue numbers for choose
  choose NUMBER                   Start from queue; close active attempt first
  feedback complete              Close the active attempt as completed
  feedback skip PERCENT           Close the active attempt at percentage watched
  feedback like|dislike           Preference feedback; does not close playback
  feedback replay                 Explicitly restart this video as a new attempt
  profile                         Rebuild and display the profile
  release                         Discard unselected queue entries (no feedback)
  reset                           Archive history after typing RESET at the prompt
  help                            Show commands
  exit                            Exit without inventing more playback events"""


def display_rows(rows: list | tuple, write: Callable[[str], None]) -> None:
    for row in rows:
        video = row.video
        label = "utility" if isinstance(row, PersonalizedRecommendation) else "inclusion_probability"
        write(f"{row.rank}. {video.source}:{video.id} | {video.title} | "
              f"topics={','.join(video.topics)} | categories={','.join(video.category_ids)} | {label}={row.score:+.6f}")
        write("   " + row.reason)


def run_loop(experiment: Experiment, read: Callable[[str], str] = input,
             write: Callable[[str], None] = print) -> None:
    """Injectable terminal I/O; all domain state lives in Experiment."""
    write(f"MoodStream experiment: seed={experiment.seed}; session={experiment.session_id}")
    write(f"History: {experiment.events_path.resolve()}; loaded {len(experiment.events)} events")
    write("SIMULATION ONLY. Select/choose/feedback are explicit actions; nothing plays automatically.")
    write(HELP)
    while True:
        try:
            words = shlex.split(read("moodstream> "))
            if not words:
                continue
            command, *args = words
            if command in ("exit", "quit") and not args:
                break
            if command == "help" and not args:
                write(HELP)
            elif command == "list" and not args:
                for category in experiment.data.catalog.categories:
                    topics = sorted({t for v in experiment.data.catalog.videos
                                     if category.id in v.category_ids for t in v.topics})
                    write(f"{category.id} (parent={category.parent_id or '-'}): {', '.join(topics)}")
            elif command == "select":
                if args == ["surprise"]:
                    experiment.select(surprise=True)
                elif len(args) in (2, 3) and args[0] == "category":
                    experiment.select(category_id=args[1], topic=args[2] if len(args) == 3 else None)
                elif len(args) == 2 and args[0] == "topic":
                    experiment.select(topic=args[1])
                else:
                    raise ValueError("Use select category ID [TOPIC], select topic TOPIC or select surprise")
                write(f"Selection: {experiment.selection}")
            elif command == "recommend" and len(args) <= 1:
                display_rows(experiment.generate(args[0] if args else "personalized"), write)
                write("Added five to queue. Use queue to see choose numbers.")
            elif command == "compare" and not args:
                comparison = experiment.compare()
                write(f"Same pool: {comparison.eligible_count}; excluded identities: {len(comparison.exclusions)}; "
                      f"batch size=5; seed={experiment.seed}")
                write("Random inclusion probabilities and personalized utilities are not directly comparable.")
                write("RANDOM (preview only, not queued)")
                display_rows(comparison.random, write)
                write("PERSONALIZED (preview only, not queued)")
                display_rows(comparison.personalized, write)
                random_positions = {(r.video.source, r.video.id): r.rank for r in comparison.random}
                personalized_positions = {(r.video.source, r.video.id): r.rank for r in comparison.personalized}
                for source, video_id in sorted(random_positions.keys() | personalized_positions.keys()):
                    write(f"ORDER {source}:{video_id}: random={random_positions.get((source, video_id), '-')} "
                          f"personalized={personalized_positions.get((source, video_id), '-')}")
            elif command == "queue" and not args:
                for index, queued in enumerate(experiment.queue, 1):
                    video = queued.video
                    write(f"{index}. {video.source}:{video.id} | {video.title}")
                if not experiment.queue:
                    write("Queue is empty.")
            elif command == "choose" and len(args) == 1:
                event = experiment.choose(int(args[0]))
                write(f"Simulated start: {event.video_id}; session={event.session_id}; start_event={event.event_id}")
            elif command == "feedback" and len(args) in (1, 2):
                event = experiment.feedback(args[0], float(args[1]) if len(args) == 2 else None)
                write(f"Recorded {event.event_type.value}: {event.video_id} at {event.playback_position_seconds:.2f}s. "
                      "Profile will rebuild from history on the next profile/recommend/compare command.")
                if args[0] == "replay":
                    write(f"Replay started a distinct attempt at 0s; start_event={experiment.current.start_event_id}")
                write(f"Attempt state: {experiment.current.state.value}. Likes/dislikes do not close playback.")
            elif command == "profile" and not args:
                write(summary(experiment.profile))
            elif command == "release" and not args:
                experiment.release_queue()
                write("Queue released; no preference events recorded.")
            elif command == "reset" and not args:
                write(f"Reset ONLY {experiment.events_path.resolve()}? Existing history will be archived.")
                confirmation = read("Type RESET to confirm, anything else cancels: ")
                if confirmation != "RESET":
                    write("Reset cancelled.")
                else:
                    backup = experiment.reset(confirmation)
                    write(f"Reset complete; archive={backup or 'no previous file'}")
            else:
                raise ValueError("Unknown command or arguments; type help")
        except (ValueError, OSError) as error:
            write(f"Error: {error}")
        except (EOFError, KeyboardInterrupt):
            write("Input ended.")
            break
    write("Goodbye. Recorded events are saved; run-local queue is discarded.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default="fixtures/experiment_catalog.json")
    parser.add_argument("--events", default=".moodstream-experiment/events.jsonl")
    parser.add_argument("--seed", type=int, help="Omit to choose and print a fresh random seed")
    parser.add_argument("--recent-window", type=int, default=10)
    args = parser.parse_args()
    try:
        path = Path(args.events).resolve()
        project = Path(__file__).resolve().parents[2]
        if path in {Path("events.jsonl").resolve(), project / "events.jsonl"}:
            raise ValueError("Use a separate experiment history path, not normal events.jsonl")
        default = Path(".moodstream-experiment/events.jsonl").resolve()
        if path.exists() and path != default:
            print(f"Custom history already exists: {path}. Loading and appending will use this file.")
            if input("Type USE to confirm or anything else to exit: ") != "USE":
                print("Cancelled; no files changed.")
                return
        data = load_experiment_catalog(args.catalog)
        seed = args.seed if args.seed is not None else random.SystemRandom().randrange(2 ** 32)
        experiment = Experiment(data, path, seed=seed, recent_window=args.recent_window)
        run_loop(experiment)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    except (EOFError, KeyboardInterrupt):
        print("Input ended; no further events recorded.")


if __name__ == "__main__":
    main()
