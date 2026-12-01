import click
import datetime
import httpx
import json
import math
import pathlib
import time

OVERALL_URL = "https://pypistats.org/api/packages/{}/overall?mirrors=true"
SYSTEM_URL = "https://pypistats.org/api/packages/{}/system"


def load_json(path):
    if path.exists():
        return json.loads(path.read_text())
    return {}


def pick_stalest(packages, last_fetched, batches):
    "Return the 1/batches of packages that were fetched longest ago"
    packages = sorted(set(packages))
    count = math.ceil(len(packages) / batches)
    # Packages that have never been fetched sort first
    packages.sort(key=lambda package: (last_fetched.get(package, ""), package))
    return packages[:count]


@click.command()
@click.argument(
    "stats_file",
    type=click.Path(file_okay=True, dir_okay=False),
)
@click.argument("packages", nargs=-1)
@click.option(
    "--state",
    "state_file",
    type=click.Path(file_okay=True, dir_okay=False),
    default="last_fetched.json",
    help="File recording when each package was last fetched",
)
@click.option(
    "--system-dir",
    type=click.Path(file_okay=False, dir_okay=True),
    help="Directory to write per-package downloads-by-system JSON to",
)
@click.option(
    "--batches",
    type=int,
    default=1,
    help="Only fetch the stalest 1/BATCHES of the packages on this run",
)
@click.option("--sleep", type=float, help="Seconds to sleep between requests")
@click.option("-v", "--verbose", is_flag=True)
def cli(stats_file, packages, state_file, system_dir, batches, sleep, verbose):
    "Fetch latest PyPI stats for the stalest of these packages and merge them to disk"
    stats_path = pathlib.Path(stats_file)
    state_path = pathlib.Path(state_file)
    stats = load_json(stats_path)
    last_fetched = load_json(state_path)

    to_fetch = pick_stalest(packages, last_fetched, batches)
    if verbose:
        print("Fetching {} of {} packages".format(len(to_fetch), len(set(packages))))

    def pause():
        if sleep:
            time.sleep(sleep)

    for package in to_fetch:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"
        )
        try:
            response = httpx.get(OVERALL_URL.format(package), timeout=30)
            pause()
            if response.status_code == 404:
                # Not on PyPI - record the attempt so it goes to the back of the queue
                click.echo("Got 404 for {}".format(package), err=True)
                last_fetched[package] = now
                continue
            response.raise_for_status()
            raw_stats = response.json()["data"]
            # Re-arrange into date: number dictionary
            stats[package] = {rs["date"]: rs["downloads"] for rs in raw_stats}
            if verbose:
                print("Fetched {}, {} days".format(package, len(stats[package])))
            if system_dir:
                response = httpx.get(SYSTEM_URL.format(package), timeout=30)
                pause()
                response.raise_for_status()
                directory = pathlib.Path(system_dir)
                directory.mkdir(parents=True, exist_ok=True)
                (directory / "{}.json".format(package)).write_text(
                    json.dumps(response.json(), indent=2) + "\n"
                )
            last_fetched[package] = now
        except (httpx.HTTPError, ValueError, KeyError) as ex:
            # Leave last_fetched alone so this package is retried on the next run
            click.echo("Error for {}: {!r}".format(package, ex), err=True)

    # Forget packages that are no longer in the list
    last_fetched = {
        package: when for package, when in last_fetched.items() if package in packages
    }
    stats_path.write_text(json.dumps(stats, indent=4, sort_keys=True))
    state_path.write_text(json.dumps(last_fetched, indent=4, sort_keys=True) + "\n")


if __name__ == "__main__":
    cli()
